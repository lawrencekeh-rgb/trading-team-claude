"""Health Monitor agent: checks data, connections and the manual kill switch.

If anything critical fails, the Project Manager blocks all new buys for the day
(exits and stop-loss tracking still run) and the Telegram message says why.
"""
from __future__ import annotations

import datetime as dt

from .common import ROOT, Report, expected_last_session, read_json

KILL_FILE = ROOT / "KILL_SWITCH"   # create this empty file to stop all new buys


def preflight(cfg, last: dict | None = None) -> Report:
    r = Report("Health Monitor")
    if KILL_FILE.exists():
        r.fail("Manual kill switch is ON (delete the KILL_SWITCH file to resume buys)")
    if cfg["account"].get("mode") != "paper":
        r.fail("Only paper mode is built. Set mode = \"paper\" in settings.toml")
    sec = cfg["secrets"]
    if not (sec.get("telegram_bot_token") and sec.get("telegram_chat_id")):
        r.warn("Telegram is not configured, so the morning message can't be sent")
    if not sec.get("sec_user_agent"):
        r.warn("SEC contact not set: EDGAR filing checks (offerings, dilution) are skipped")
    last = read_json("last_run.json", {}) if last is None else last
    if last.get("telegram_ok") is False:
        r.warn(f"Last Telegram send failed: {last.get('telegram_msg', '')}")
    if last.get("finished_at"):
        age = dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(last["finished_at"])
        if age > dt.timedelta(days=4):
            r.warn(f"Previous successful run was {age.days} days ago")
    if last.get("status") == "running":
        r.warn("The previous run crashed before finishing (see logs/)")
    return r


def check_data(r: Report, prices: dict, wanted: list[str]) -> None:
    if "SPY" not in prices:
        r.fail("No SPY data downloaded: market data source is down")
        return
    cov = len([t for t in wanted if t in prices]) / max(len(wanted), 1)
    r.data["coverage"] = round(cov * 100, 1)
    r.data["tickers"] = len(prices)
    if cov < 0.6:
        r.fail(f"Only {cov:.0%} of stocks downloaded")
    elif cov < 0.9:
        r.warn(f"Only {cov:.0%} of stocks downloaded")
    last = prices["SPY"].index[-1].date()
    exp = expected_last_session()
    r.data["last_bar"] = str(last)
    r.data["expected_bar"] = str(exp)
    lag = (exp - last).days
    if lag > 4:
        r.fail(f"Market data is stale: last bar {last}, expected {exp}")
    elif lag > 0:
        r.warn(f"Last bar is {last}, expected {exp} (US holiday or data delay)")
    stale = [t for t in wanted if t in prices and prices[t].index[-1].date() < last]
    if len(stale) > 0.2 * len(wanted):
        r.warn(f"{len(stale)} stocks have no bar for {last}")
    r.data["stale"] = stale[:20]


def finish(r: Report) -> Report:
    if r.status == "ok":
        r.summary = "All systems normal"
    else:
        r.summary = "; ".join(r.issues)
    return r
