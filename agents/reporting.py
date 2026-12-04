"""Reporting agent: morning Telegram message, weekly summary, and the dashboard page."""
from __future__ import annotations

import base64
import datetime as dt
import html
import json
import shutil
from pathlib import Path
from zoneinfo import ZoneInfo

from .common import NY, ROOT, Report, esc, read_json

ICON = {"ok": "✅", "warn": "⚠️", "fail": "⛔"}


def _fmt_time(t: dt.datetime) -> str:
    return f"{t:%a} {t.day} {t:%b}, {t.hour % 12 or 12}:{t:%M} {'AM' if t.hour < 12 else 'PM'}"


def open_time(cfg, last_session: str) -> str:
    d = dt.date.fromisoformat(last_session) + dt.timedelta(days=1)
    while d.weekday() >= 5:
        d += dt.timedelta(days=1)
    t = dt.datetime.combine(d, dt.time(9, 30), NY).astimezone(ZoneInfo(cfg["report"]["timezone"]))
    return _fmt_time(t) + " SGT"


# --------------------------------------------------------------------------- Telegram
def telegram_text(cfg, D: dict) -> str:
    g = D["regime"]
    L = []
    L.append(f"📊 <b>Trading Team PM · {esc(D['local_date'])}</b>")
    L.append(f"US close {g['date']} · <i>PAPER mode: no real orders placed</i>")
    L.append("")
    trend = "risk-ON ✅" if g["spy_up"] else "risk-OFF ⛔"
    L.append(f"<b>Market</b>: SPY ${g['spy']:.2f} ({g['spy_1d']:+.1%}), {g['spy_vs200']:+.1%} vs 200-day → {trend}")
    if g["crossed"]:
        L.append(f"⚠️ <b>SPY just crossed {g['crossed']} its 200-day average.</b> "
                 + ("Plan: cut risk, no new satellite buys." if g["crossed"] == "below" else "Satellite buys allowed again."))
    core = " · ".join(f"{k} ${v:,.0f}" for k, v in D["core"].items())
    L.append(f"<b>Core ({cfg['account']['core_pct']}%)</b>: hold {core}. No action.")
    L.append("")
    when = D["next_open"]
    if D["buys"]:
        L.append(f"🟢 <b>BUY at the next US open ({esc(when)})</b>")
        for i, a in enumerate(D["buys"], 1):
            L.append(f"{i}. <b>{a['ticker']}</b> · {a['strategy']} ({esc(a['theme'])})")
            L.append(f"   Buy ≈ ${a['size']:,.0f} (~{a['shares_est']:.2f} sh @ ${a['close']:.2f}); "
                     f"skip if it opens above ${a['limit']:.2f}")
            L.append(f"   Stop order: <b>${a['stop_est']:.2f}</b> (−{cfg['risk']['stop_loss_pct']}% from fill) · "
                     f"max loss ≈ ${a['max_loss']:.0f}")
            L.append(f"   Sell rule: {'close below 50-day avg' if a['exit'] == 'SMA50' else 'close 3×ATR below best close'}")
            L.append(f"   Why: {esc(a['reason'])}")
            if a.get("earnings"):
                L.append(f"   Next earnings: {a['earnings']}")
    else:
        L.append("🟢 <b>BUY</b>: none today")
        if D["halt"]:
            L.append(f"   New buys halted: {esc('; '.join(D['halt']))}")
    if D["sells"]:
        L.append("")
        L.append(f"🔴 <b>SELL at the next US open ({esc(when)})</b>")
        for p in D["sells"]:
            L.append(f"• <b>{p['ticker']}</b> ({p['unreal_pct']:+.1f}%): {esc(p['exit_reason'])}")
    if D["closed"]:
        L.append("")
        L.append("📕 <b>Closed (paper)</b>")
        for c in D["closed"]:
            L.append(f"• {c['ticker']} {c['ret_pct']:+.1f}% (${c['pnl']:+.2f}): {esc(c['reason'])}")
    if D["positions"]:
        L.append("")
        L.append("📌 <b>Holding</b>")
        for p in D["positions"]:
            if p.get("exit_pending"):
                continue
            L.append(f"• {p['ticker']} {p['unreal_pct']:+.1f}% · stop ${p['stop']:.2f} · "
                     f"sell if close < ${p['exit_line']:.2f} ({p['exit_line_label']})")
    if D["discuss"]:
        L.append("")
        L.append("💬 <b>Discuss (not auto-bought)</b>: " +
                 ", ".join(f"{d['ticker']} ({esc(d['note'])})" for d in D["discuss"]))
    if D["watch"]:
        L.append("")
        L.append("👀 <b>Watch: one strong day from a buy signal</b>")
        for w in D["watch"][:5]:
            L.append(f"• {w['ticker']} ${w['close']:.2f}: needs close > ${w['trigger']:.2f} "
                     f"on ≥{w['vol_needed'] / 1e6:.1f}M shares")
    if D["rejected"]:
        L.append("")
        L.append("🚫 <b>Signals blocked by risk rules</b>")
        for x in D["rejected"][:5]:
            L.append(f"• {x['ticker']} ({x['strategy']}): {esc(x['why'])}")
    rk = D["risk"]
    L.append("")
    L.append(f"🛡 <b>Risk</b>: satellite ${rk['equity']:,.0f} ({rk['drawdown_pct']:+.1f}% from peak, "
             f"halt at −{rk['max_drawdown_pct']}%) · cash ${rk['cash']:,.0f} · "
             f"slots {len(D['positions'])}/{rk['max_slots']}")
    if D["held_events"]:
        L.append("📅 <b>Held stocks with earnings soon</b>: " + esc("; ".join(D["held_events"])))
    if D["macro"]:
        L.append("")
        L.append("📰 <b>Market news</b>")
        for h in D["macro"][:3]:
            L.append(f"• {esc(h['title'])}")
    hs = D["health"]
    L.append("")
    L.append(f"{ICON[hs['status']]} <b>System</b>: {esc(hs['summary'])}")
    if D.get("weekly"):
        L.append("")
        L += weekly_lines(D)
    if D.get("dashboard_url"):
        L.append(f'\n<a href="{D["dashboard_url"]}">Open dashboard</a>')
    return "\n".join(L)


def weekly_lines(D) -> list[str]:
    w = D["weekly"]
    L = ["🗓 <b>Weekly summary</b>",
         f"Satellite: ${w['start']:,.0f} → ${w['end']:,.0f} ({w['ret']:+.1%}); SPY {w['spy_ret']:+.1%}",
         f"Closed trades this week: {w['n_closed']} (wins {w['wins']}), P&amp;L ${w['pnl']:+.2f}"]
    for s in D.get("review", []):
        L.append(f"• {s['id']} [{s['status']}]: {s['n']} trades in 12m, avg {s['avg']:+.1%}/trade, "
                 f"edge vs random {s['edge']:+.1%}")
    return L


# --------------------------------------------------------------------------- dashboard
CSS = """
:root{--bg:#f7f7f5;--card:#fff;--ink:#1d1d1b;--muted:#6b6b66;--line:#e4e2dc;--good:#1a7f4b;--bad:#b42318;--warn:#a15c00;--accent:#3557c5}
@media (prefers-color-scheme:dark){:root{--bg:#141413;--card:#1e1e1c;--ink:#ecebe6;--muted:#a3a29b;--line:#33322f;--good:#4cc38a;--bad:#ff7a6e;--warn:#f0b24a;--accent:#8ea6ff}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 -apple-system,Segoe UI,Roboto,sans-serif}
main{max-width:1100px;margin:0 auto;padding:20px 16px 60px}h1{font-size:22px;margin:0}h2{font-size:16px;margin:0 0 10px}
.sub{color:var(--muted);font-size:13px}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin:16px 0}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px;margin:12px 0;overflow-x:auto}
.k{color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:.04em}.v{font-size:22px;font-weight:600;font-variant-numeric:tabular-nums}
table{border-collapse:collapse;width:100%;font-size:14px;font-variant-numeric:tabular-nums}th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--muted);font-weight:500;font-size:12px}.good{color:var(--good)}.bad{color:var(--bad)}.warn{color:var(--warn)}
.pill{display:inline-block;padding:1px 8px;border-radius:99px;font-size:12px;border:1px solid var(--line)}
.banner{padding:10px 14px;border-radius:8px;border:1px solid var(--line);background:var(--card);margin:8px 0}
a{color:var(--accent)}svg text{fill:var(--muted);font-size:11px}
"""


def _t(rows, cols, empty="None"):
    if not rows:
        return f'<p class="sub">{empty}</p>'
    h = "".join(f"<th>{html.escape(c[0])}</th>" for c in cols)
    body = ""
    for r in rows:
        body += "<tr>" + "".join(f"<td>{c[1](r)}</td>" for c in cols) + "</tr>"
    return f"<table><thead><tr>{h}</tr></thead><tbody>{body}</tbody></table>"


def _pct(x, d=1):
    if x is None or x != x:
        return "–"
    cls = "good" if x > 0 else ("bad" if x < 0 else "")
    return f'<span class="{cls}">{x:+.{d}f}%</span>'


def _chart(eq: list[dict]) -> str:
    if len(eq) < 2:
        return '<p class="sub">The equity chart appears after the second daily run.</p>'
    W, H, P = 1000, 220, 30
    e0, s0 = eq[0]["equity"], eq[0]["spy"]
    a = [x["equity"] / e0 * 100 for x in eq]
    b = [x["spy"] / s0 * 100 for x in eq]
    lo, hi = min(a + b), max(a + b)
    hi = hi if hi > lo else lo + 1
    xs = lambda i: P + i * (W - 2 * P) / (len(eq) - 1)
    ys = lambda v: H - P - (v - lo) / (hi - lo) * (H - 2 * P)
    pa = " ".join(f"{xs(i):.1f},{ys(v):.1f}" for i, v in enumerate(a))
    pb = " ".join(f"{xs(i):.1f},{ys(v):.1f}" for i, v in enumerate(b))
    return (f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="Satellite vs SPY">'
            f'<polyline points="{pb}" fill="none" stroke="var(--muted)" stroke-width="1.5" stroke-dasharray="4 3"/>'
            f'<polyline points="{pa}" fill="none" stroke="var(--accent)" stroke-width="2.2"/>'
            f'<text x="{P}" y="14">Satellite (solid) vs SPY (dashed), both start at 100 · {eq[0]["date"]} → {eq[-1]["date"]}</text>'
            f'<text x="{P}" y="{H - 8}">{lo:.0f}</text><text x="{P}" y="{P}">{hi:.0f}</text></svg>')


def dashboard_html(cfg, D) -> str:
    g, rk = D["regime"], D["risk"]
    e = html.escape
    cards = [("Market", "risk-ON" if g["spy_up"] else "risk-OFF", f"SPY {g['spy_vs200']:+.1%} vs 200-day"),
             ("Satellite", f"${rk['equity']:,.0f}", f"{rk['drawdown_pct']:+.1f}% from peak · halt at −{rk['max_drawdown_pct']}%"),
             ("Cash", f"${rk['cash']:,.0f}", f"min position ${rk['min_position']:.0f} (fees)"),
             ("Positions", f"{len(D['positions'])}/{rk['max_slots']}", f"{len(D['buys'])} buys · {len(D['sells'])} sells next open"),
             ("System", D["health"]["status"].upper(), e(D["health"]["summary"])[:80])]
    grid = "".join(f'<div class="card"><div class="k">{k}</div><div class="v">{v}</div><div class="sub">{s}</div></div>'
                   for k, v, s in cards)
    banners = ""
    if D["halt"]:
        banners += f'<div class="banner bad">New buys halted: {e("; ".join(D["halt"]))}</div>'
    if g["crossed"]:
        banners += f'<div class="banner warn">SPY just crossed {g["crossed"]} its 200-day average.</div>'
    buys = _t(D["buys"], [
        ("Stock", lambda a: f"<b>{a['ticker']}</b><br><span class='sub'>{e(a['theme'])}</span>"),
        ("Strategy", lambda a: a["strategy"]),
        ("Buy", lambda a: f"≈${a['size']:,.0f} @ ~${a['close']:.2f}<br><span class='sub'>skip above ${a['limit']:.2f}</span>"),
        ("Stop order", lambda a: f"${a['stop_est']:.2f}"),
        ("Sell rule", lambda a: "close < 50-day avg" if a["exit"] == "SMA50" else "3×ATR trail"),
        ("Why", lambda a: e(a["reason"]) + (f"<br><span class='sub'>earnings {a['earnings']}</span>" if a.get("earnings") else "")),
    ], "No buy signals passed the risk rules today.")
    sells = _t(D["sells"], [("Stock", lambda p: f"<b>{p['ticker']}</b>"), ("P&L", lambda p: _pct(p["unreal_pct"])),
                            ("Reason", lambda p: e(p["exit_reason"]))], "No sells due.")
    pos = _t([p for p in D["positions"]], [
        ("Stock", lambda p: f"<b>{p['ticker']}</b><br><span class='sub'>{p['strategy']} · since {p['entry_date']}</span>"),
        ("Entry", lambda p: f"${p['entry_price']:.2f}"), ("Last", lambda p: f"${p['last_close']:.2f}"),
        ("P&L", lambda p: _pct(p["unreal_pct"])), ("Stop order", lambda p: f"${p['stop']:.2f}"),
        ("Sell line", lambda p: f"${p['exit_line']:.2f}<br><span class='sub'>{p['exit_line_label']}</span>"),
        ("Status", lambda p: '<span class="bad">sell next open</span>' if p.get("exit_pending") else "hold"),
    ], "No open positions.")
    watch = _t(D["watch"], [("Stock", lambda w: f"<b>{w['ticker']}</b>"), ("Theme", lambda w: e(w["theme"])),
                            ("Close", lambda w: f"${w['close']:.2f}"), ("Trigger close", lambda w: f"${w['trigger']:.2f}"),
                            ("Volume needed", lambda w: f"{w['vol_needed'] / 1e6:.1f}M"),
                            ("3-mo vs SPY", lambda w: _pct(w["rs63"] * 100, 0))], "Nothing near a trigger.")
    rej = _t(D["rejected"] + [dict(d, why=d["note"]) for d in D["discuss"]],
             [("Stock", lambda x: f"<b>{x['ticker']}</b>"), ("Strategy", lambda x: x["strategy"]),
              ("Blocked because", lambda x: e(x["why"]))], "No signals were blocked.")
    roster = _t([dict(id=k, **v) for k, v in D["roster"].items()], [
        ("ID", lambda s: f"<b>{s['id']}</b>"), ("Status", lambda s: f'<span class="pill">{s["status"]}</span>'),
        ("Rule", lambda s: e(s["rule"])), ("Long-run backtest", lambda s: e(s["backtest"])),
        ("Last review", lambda s: (f"{s['last']['n']} trades, avg {s['last']['avg']:+.1%}, edge {s['last']['edge']:+.1%}"
                                   if s.get("last") else "–"))])
    news_rows = []
    for t, v in D["news"].items():
        for h in v.get("headlines", [])[:2]:
            news_rows.append(dict(t=t, **h))
    news = _t(news_rows, [("Stock", lambda h: h["t"]),
                          ("Headline", lambda h: f'<a href="{e(h["link"])}" rel="noopener">{e(h["title"])}</a>'),
                          ("Tone", lambda h: {"neg": '<span class="bad">negative</span>',
                                              "pos": '<span class="good">positive</span>'}.get(h["tone"], ""))],
              "No stock headlines.")
    macro = "".join(f'<li><a href="{e(h["link"])}" rel="noopener">{e(h["title"])}</a></li>' for h in D["macro"][:8])
    jr = _t(D["journal"], [("Date", lambda j: j["date"]), ("Event", lambda j: j["event"]),
                           ("Stock", lambda j: j["ticker"]), ("Strategy", lambda j: j["strategy"]),
                           ("Price", lambda j: j["price"]), ("Return", lambda j: f"{float(j['ret_pct']):+.1f}%" if j["ret_pct"] not in ("", None) else ""),
                           ("Reason", lambda j: e(j["reason"]))], "No trades yet.")
    agents = _t(D["agents"], [("Agent", lambda a: a["agent"]), ("Status", lambda a: ICON[a["status"]]),
                              ("Report", lambda a: e(a["summary"]))])
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">
<title>Trading Team Dashboard</title><style>{CSS}</style></head><body><main>
<h1>Trading Team Dashboard</h1>
<div class="sub">Updated {e(D['local_stamp'])} · US close {g['date']} · PAPER mode, no real orders · next US open {e(D['next_open'])}</div>
{banners}<div class="grid">{grid}</div>
<div class="card"><h2>Buy at the next US open</h2>{buys}</div>
<div class="card"><h2>Sell at the next US open</h2>{sells}</div>
<div class="card"><h2>Open positions (paper)</h2>{pos}</div>
<div class="card"><h2>Satellite vs SPY</h2>{_chart(D['equity'])}</div>
<div class="card"><h2>Core holdings ({cfg['account']['core_pct']}%)</h2><p>{' · '.join(f'{k}: ${v:,.0f}' for k, v in D['core'].items())}. Hold; the warning to cut risk is SPY closing below its 200-day average.</p></div>
<div class="card"><h2>Watch list: one strong day from a signal</h2>{watch}</div>
<div class="card"><h2>Signals blocked by the Risk Manager</h2>{rej}</div>
<div class="card"><h2>Strategies</h2>{roster}<p class="sub">{e(D.get('review_note', ''))}</p></div>
<div class="card"><h2>Market news</h2><ul>{macro or '<li class="sub">No headlines</li>'}</ul><h2>Stock news</h2>{news}</div>
<div class="card"><h2>Trade journal</h2>{jr}</div>
<div class="card"><h2>Agent reports to the PM</h2>{agents}</div>
<p class="sub">Signals come from rules backtested 2000 to now; none beat simply holding SPY on returns, but they lost far less in crashes. Paper-trade before using real money. Not financial advice.</p>
</main></body></html>"""


def publish(cfg, page: str, r: Report) -> str | None:
    dcfg = cfg["dashboard"]
    out = ROOT / dcfg["output_dir"]
    out.mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_text(page, encoding="utf-8")
    r.data["path"] = str(out / "index.html")
    url = None
    if dcfg.get("copy_to"):
        try:
            Path(dcfg["copy_to"]).mkdir(parents=True, exist_ok=True)
            shutil.copy(out / "index.html", Path(dcfg["copy_to"]) / "index.html")
        except Exception as ex:
            r.warn(f"Copy to {dcfg['copy_to']} failed: {ex}")
    repo, tok = dcfg.get("github_pages_repo"), cfg["secrets"].get("github_token")
    if repo and tok:
        import requests
        api = f"https://api.github.com/repos/{repo}/contents/{dcfg['github_pages_path']}"
        h = {"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"}
        try:
            cur = requests.get(api, headers=h, params={"ref": dcfg["github_pages_branch"]}, timeout=30)
            body = dict(message="Update dashboard", branch=dcfg["github_pages_branch"],
                        content=base64.b64encode(page.encode()).decode())
            if cur.status_code == 200:
                body["sha"] = cur.json()["sha"]
            res = requests.put(api, headers=h, data=json.dumps(body), timeout=60)
            if res.status_code not in (200, 201):
                r.warn(f"GitHub Pages upload failed: HTTP {res.status_code}")
        except Exception as ex:
            r.warn(f"GitHub Pages upload failed: {ex}")
    if repo:
        owner, name = repo.split("/", 1)
        url = f"https://{owner}.github.io/{name}/"
    return url


def weekly_stats(book, journal_rows, days=7) -> dict:
    eq = book.get("equity", [])
    since = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    wk = [x for x in eq if x["date"] >= since] or eq[-1:]
    prev = [x for x in eq if x["date"] < since]
    a = prev[-1] if prev else wk[0]
    b = wk[-1]
    closed = [j for j in journal_rows if j["event"] == "CLOSE" and j["date"] >= since]
    return dict(start=a["equity"], end=b["equity"], ret=b["equity"] / a["equity"] - 1,
                spy_ret=b["spy"] / a["spy"] - 1, n_closed=len(closed),
                wins=sum(1 for j in closed if float(j["ret_pct"] or 0) > 0),
                pnl=sum(float(j["pnl"] or 0) for j in closed))
