"""Risk Manager agent: plain-code rules only. No AI, so it can't be talked out of a limit.

Account-level
  * satellite drawdown >= max_drawdown_pct from its peak -> no new buys (kill switch)
  * health failure or manual KILL_SWITCH file            -> no new buys
  * SPY below its 200-day and regime_filter = true        -> no new buys
Per buy
  * open + pending positions < max_positions, and <= max_per_theme per basket
  * at most max_new_buys_per_day
  * size = min(equal slot, the size at which a -stop% loss costs risk_per_trade_pct of
    total capital, available cash); round-trip fees must be <= max_fee_drag_pct of it
  * price above discuss_price_above -> listed for discussion instead
  * News & Events blocks (earnings soon, offering / dilution filings)
"""
from __future__ import annotations

from .common import Report


def equity(book, feats) -> float:
    val = book["cash"]
    for p in book["positions"]:
        f = feats.get(p["ticker"])
        px = float(f.close.iloc[-1]) if f is not None else p["entry_price"]
        val += p["shares"] * px
    return val


def run(cfg, book, feats, candidates: list[dict], news: dict, regime: dict, health_ok: bool) -> Report:
    r = Report("Risk Manager")
    rk, acct = cfg["risk"], cfg["account"]
    eq = equity(book, feats)
    book["peak"] = max(book.get("peak", eq), eq)
    dd = eq / book["peak"] - 1
    min_pos = 2 * rk["fee_per_order"] / (rk["max_fee_drag_pct"] / 100)
    risk_cap = acct["capital_usd"] * rk["risk_per_trade_pct"] / 100 / (rk["stop_loss_pct"] / 100)
    slot = max(eq / rk["max_positions"], min_pos)
    max_slots = min(rk["max_positions"], int(eq // min_pos)) if eq >= min_pos else 0
    r.data.update(equity=eq, peak=book["peak"], drawdown_pct=dd * 100, cash=book["cash"], min_position=min_pos,
                  risk_cap=risk_cap, slot=min(slot, risk_cap), max_slots=max_slots,
                  max_drawdown_pct=rk["max_drawdown_pct"])

    halt = []
    if dd <= -rk["max_drawdown_pct"] / 100:
        halt.append(f"satellite is {dd:.1%} below its peak (limit -{rk['max_drawdown_pct']}%)")
    if not health_ok:
        halt.append("a system health check failed")
    if rk.get("regime_filter") and not regime["spy_up"]:
        halt.append("SPY is below its 200-day average (risk-off)")
    r.data["halt"] = halt

    held = {p["ticker"] for p in book["positions"]} | {o["ticker"] for o in book["pending"]}
    n_open = len(held)
    themes: dict[str, int] = {}
    for p in book["positions"] + book["pending"]:
        themes[p["theme"]] = themes.get(p["theme"], 0) + 1
    cash = book["cash"] - sum(o["size"] + rk["fee_per_order"] for o in book["pending"])
    approved, rejected, discuss = [], [], []
    for c in candidates:
        t = c["ticker"]
        ev = news.get(t, {})
        why = None
        if halt:
            why = "no new buys: " + halt[0]
        elif t in held:
            why = "already held or ordered"
        elif ev.get("blocks"):
            why = "event risk: " + ev["blocks"][0]
        elif n_open >= max_slots:
            why = f"all {max_slots} position slots in use" if max_slots else \
                f"satellite too small: a fee-efficient position needs at least ${min_pos:.0f}"
        elif len(approved) >= rk["max_new_buys_per_day"]:
            why = f"daily limit of {rk['max_new_buys_per_day']} new buys reached"
        elif themes.get(c["theme"], 0) >= rk["max_per_theme"] and not c["theme"].startswith("other"):
            why = f"already {rk['max_per_theme']} stocks in {c['theme']}"
        elif c["close"] > rk["discuss_price_above"]:
            discuss.append(dict(c, note=f"price ${c['close']:.0f} is above ${rk['discuss_price_above']}"))
            continue
        if why is None:
            size = min(slot, risk_cap, cash - rk["fee_per_order"])
            if size < min_pos:
                why = f"only ${max(cash, 0):.0f} cash free; a fee-efficient position needs ${min_pos:.0f}"
        if why:
            rejected.append(dict(c, why=why))
            continue
        stop_est = c["close"] * (1 - rk["stop_loss_pct"] / 100)
        a = dict(c, size=round(size, 2), shares_est=size / c["close"], stop_est=stop_est,
                 limit=c["close"] * (1 + rk["max_gap_chase_pct"] / 100),
                 max_loss=size * rk["stop_loss_pct"] / 100 + 2 * rk["fee_per_order"],
                 context="; ".join(ev.get("notes", [])))
        approved.append(a)
        cash -= size + rk["fee_per_order"]
        n_open += 1
        themes[c["theme"]] = themes.get(c["theme"], 0) + 1
        held.add(t)
    r.data.update(approved=approved, rejected=rejected, discuss=discuss)
    core = acct["capital_usd"] * acct["core_pct"] / 100
    r.data["core"] = {e: core / len(acct["core_etfs"]) for e in acct["core_etfs"]}
    if halt:
        r.warn("New buys halted: " + "; ".join(halt))
    r.summary = (f"Satellite ${eq:,.0f} ({dd:+.1%} from peak), {n_open}/{max_slots} slots used; "
                 f"approved {len(approved)}, rejected {len(rejected)}")
    return r
