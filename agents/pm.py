"""Project Manager agent: runs the team in order and turns their reports into one decision.

Order of work each morning (Singapore time, after the US close):
  1. Health Monitor   pre-flight: kill switch, settings, last run
  2. Market data      download ~2 years of daily bars; Health checks coverage and freshness
  3. Strategy Builder roster + weekly re-test -> which strategies may trade
  4. Execution        fill yesterday's paper orders at today's real open
  5. Position Monitor stop-loss hits, exit signals, updated sell lines
  6. Signal Scanner   today's buy signals and near-trigger watch list
  7. News & Events    earnings dates, SEC red flags, headlines for candidates + holdings
  8. Risk Manager     approves / rejects each buy, sizes it, sets the stop
  9. Execution        approved buys become orders for the next open
 10. Journal          writes every event with its reason
 11. Reporting        Telegram message + dashboard page

The PM's own rule: if any critical agent fails, no new buys that day, but exits
and stops are still tracked and you are told why.
"""
from __future__ import annotations

import datetime as dt
import traceback

from . import execution, health, journal, monitor, news, reporting, risk, scanner, strategy
from .common import Report, now_local, read_json, telegram_send, telegram_send_file, write_json
from .market_data import download, universe


def run(cfg, send: bool = True, weekly: bool | None = None, save: bool = True, use_cache: bool = True) -> dict:
    started = dt.datetime.now(dt.timezone.utc).isoformat()
    last = read_json("last_run.json", {})
    if save:
        write_json("last_run.json", dict(last, status="running", started_at=started))
    loc = now_local(cfg)
    if weekly is None:
        weekly = loc.strftime("%a") == cfg["report"]["weekly_day"]
    reports: list[Report] = []
    jr = journal.Journal()

    hr = health.preflight(cfg, last)
    wanted = universe(cfg)
    prices = download(wanted, cfg["scanner"]["history"], use_cache=use_cache)
    health.check_data(hr, prices, wanted)
    if hr.status == "fail" and "SPY" not in prices:
        health.finish(hr)
        msg = f"⛔ <b>Trading Team</b>: run stopped. {hr.summary}"
        if send:
            telegram_send(cfg, msg)
        if save:
            write_json("last_run.json", dict(last, status="failed", started_at=started, error=hr.summary))
        return dict(error=hr.summary)

    feats = scanner.build_features(prices)
    reg = scanner.regime(prices)
    session = reg["date"]
    book = execution.load_book(cfg)
    new_session = book.get("last_session") != session

    sr, ros = strategy.run(cfg, feats, journal.stats(), weekly)
    reports.append(sr)

    er = execution.run(cfg, book, feats, jr)
    reports.append(er)
    mr = monitor.run(cfg, book, feats, jr)
    reports.append(mr)

    scr = scanner.run(cfg, feats, sr.data["tradable"])
    reports.append(scr)
    cands = scr.data["candidates"] if new_session else []
    held = [p["ticker"] for p in book["positions"]]
    nr = news.run(cfg, [c["ticker"] for c in cands[:15]], held)
    reports.append(nr)
    ev = nr.data["stocks"]
    for c in cands:
        c["earnings"] = ev.get(c["ticker"], {}).get("earnings")

    health.finish(hr)
    rr = risk.run(cfg, book, feats, cands, ev, reg, health_ok=hr.status != "fail")
    reports.append(rr)

    if new_session:
        execution.place_orders(cfg, book, rr.data["approved"], session, jr, er)
        for x in rr.data["rejected"]:
            jr.log(date=session, event="REJECT", ticker=x["ticker"], strategy=x["strategy"], price=x["close"],
                   reason=x["why"])
        eq = risk.equity(book, feats)
        book["equity"] = [e for e in book.get("equity", []) if e["date"] != session] + \
                         [dict(date=session, equity=round(eq, 2), spy=reg["spy"])]
        book["started"] = book.get("started") or session
        book["last_session"] = session

    jrep = journal.report(jr)
    reports.append(jrep)
    reports.insert(0, hr)

    D = dict(local_date=f"{loc:%a} {loc.day} {loc:%b %Y}", local_stamp=f"{loc:%Y-%m-%d %H:%M} SGT",
             regime=reg, core=rr.data["core"], buys=rr.data["approved"], sells=mr.data["sell_next_open"],
             closed=mr.data["closed"], positions=book["positions"], discuss=rr.data["discuss"],
             watch=scr.data["watch"], rejected=rr.data["rejected"], halt=rr.data["halt"], risk=rr.data,
             held_events=nr.data["held_events"], macro=nr.data["market"], news=ev,
             health=dict(status=hr.status, summary=hr.summary), roster=sr.data["roster"],
             review=sr.data.get("review", []), review_note=sr.data.get("review_note", ""),
             equity=book.get("equity", []), journal=jrep.data["recent"],
             next_open=reporting.open_time(cfg, session),
             agents=[dict(agent=r.agent, status=r.status, summary=r.summary) for r in reports])
    if not new_session:
        D["halt"] = D["halt"] + [f"no new US session since {session} (holiday or already processed)"]
    if weekly and book.get("equity"):
        D["weekly"] = reporting.weekly_stats(book, journal.read_all() + jr.rows)

    rep = Report("Reporting")
    url = reporting.publish(cfg, reporting.dashboard_html(cfg, D), rep)
    D["dashboard_url"] = url
    text = reporting.telegram_text(cfg, D)
    ok, msg = (False, "not sent (--no-telegram)")
    if send:
        ok, msg = telegram_send(cfg, text)
        if ok and weekly and cfg["report"].get("send_dashboard_file_weekly"):
            telegram_send_file(cfg, rep.data["path"], "Weekly dashboard")
    rep.summary = f"Dashboard written; Telegram {msg}"
    D["telegram_text"] = text

    if save:
        jr.save()
        execution.save_book(book)
        write_json("last_run.json", dict(status="ok", started_at=started,
                                         finished_at=dt.datetime.now(dt.timezone.utc).isoformat(),
                                         session=session, telegram_ok=ok if send else None, telegram_msg=msg))
    D["reports"] = reports
    return D


def safe_run(cfg, **kw) -> dict:
    try:
        return run(cfg, **kw)
    except Exception:
        tb = traceback.format_exc()
        if kw.get("send", True):
            telegram_send(cfg, "⛔ <b>Trading Team</b>: the morning run crashed. No new buys today.\n"
                               f"<code>{tb[-1500:].replace('<', '&lt;')}</code>")
        raise
