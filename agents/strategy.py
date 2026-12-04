"""Strategy Builder agent.

Keeps the strategy roster (state/strategies.json) and, once a week, re-tests
every strategy on the last year of data against a random-entry baseline with
the same exits. It also reads live paper results from the Journal.

Status ladder:  candidate -> active -> probation -> retired
  * active: the scanner may buy with it
  * probation: still trades, flagged in the report (edge < -1%/trade on >= 20 trades,
    or live paper average < -2% on >= 10 closed trades)
  * retired: two reviews in a row on probation; no new buys
  * candidate: watched and reported only. Promotion needs your OK
    (set auto_promote = true, or add it to [scanner].strategies).

For new ideas, run strategy_lab.py (the research engine) monthly; promoted
ideas whose IDs exist in signals.STRATEGIES are added here as candidates.
"""
from __future__ import annotations

import datetime as dt
import json
import random

import numpy as np

from .common import ROOT, Report, read_json, write_json
from .signals import STRATEGIES, simulate


def roster(cfg) -> dict:
    ros = read_json("strategies.json", {})
    for sid, s in STRATEGIES.items():
        if sid not in ros:
            ros[sid] = dict(status="active" if sid in cfg["scanner"]["strategies"] else s["default_status"],
                            history=[])
        elif sid in cfg["scanner"]["strategies"] and ros[sid]["status"] == "candidate":
            ros[sid]["status"] = "active"        # you approved it in settings.toml
    return ros


def tradable(cfg, ros) -> list[str]:
    return [s for s, v in ros.items() if v["status"] in ("active", "probation") and s in STRATEGIES]


def import_lab(cfg, ros, r: Report) -> None:
    p = (ROOT / cfg["strategy"]["strategy_lab_promoted"]).resolve()
    if not p.exists():
        return
    try:
        ids = [x["id"] for x in json.loads(p.read_text())]
    except Exception:
        return
    new = [i for i in ids if i in STRATEGIES and i not in ros]
    for i in new:
        ros[i] = dict(status="candidate", history=[])
    unknown = [i for i in ids if i not in STRATEGIES]
    if unknown:
        r.data["lab_needs_code"] = unknown


def review(cfg, feats: dict, ros: dict, journal_stats: dict, r: Report) -> None:
    """Weekly re-test on the last `lookback_days` bars of every liquid stock."""
    look = cfg["strategy"]["lookback_days"]
    rk = cfg["risk"]
    stop = rk["stop_loss_pct"] / 100
    capital = cfg["account"]["capital_usd"] * (100 - cfg["account"]["core_pct"]) / 100
    pos_size = max(capital / rk["max_positions"], 2 * rk["fee_per_order"] / (rk["max_fee_drag_pct"] / 100))
    cost = 2 * rk["slippage_pct"] / 100 + 2 * rk["fee_per_order"] / pos_size
    cost_big = 2 * rk["slippage_pct"] / 100
    rng = random.Random(7)
    base = {"SMA50": [], "TRAIL": []}
    res = {sid: [] for sid in STRATEGIES}
    for t, f in feats.items():
        if len(f) < look + 60:
            continue
        st = len(f) - look
        liq = ((f.close >= cfg["scanner"]["min_price"]) & (f.dollar_vol >= cfg["scanner"]["min_dollar_volume"])).values
        for sid, s in STRATEGIES.items():
            sig = s["signal"](f).fillna(False).values & liq
            res[sid] += simulate(f, sig, s["exit"], stop, cost_big, st)
        # random-entry baseline: 4 random liquid days per stock per exit type
        days = [i for i in range(st, len(f) - 2) if liq[i]]
        for mode in base:
            for d in rng.sample(days, min(4, len(days))):
                sig = np.zeros(len(f), bool)
                sig[d] = True
                base[mode] += simulate(f, sig, mode, stop, cost_big, d)
    today = str(dt.date.today())
    rows = []
    for sid, s in STRATEGIES.items():
        tr = np.array(res[sid])
        b = np.mean(base[s["exit"]]) if base[s["exit"]] else 0.0
        n = len(tr)
        avg = float(tr.mean()) if n else 0.0
        edge = avg - b
        live = journal_stats.get(sid, {})
        rec = dict(date=today, n=n, win=float((tr > 0).mean()) if n else None, avg=avg, baseline=float(b),
                   edge=edge, small_acct_avg=avg - (cost - cost_big), live_n=live.get("n", 0),
                   live_avg=live.get("avg"))
        v = ros.setdefault(sid, dict(status=s["default_status"], history=[]))
        prev = v["status"]
        bad = (n >= 20 and edge < -0.01) or (live.get("n", 0) >= 10 and (live.get("avg") or 0) < -0.02)
        good = n >= 20 and edge > 0.01
        if prev == "active" and bad:
            v["status"] = "probation"
        elif prev == "probation":
            v["status"] = "retired" if bad else "active"
        elif prev == "retired" and good:
            v["status"] = "candidate"
        elif prev == "candidate" and good and cfg["strategy"].get("auto_promote"):
            v["status"] = "active"
        rec["status"] = v["status"]
        v["history"] = (v["history"] + [rec])[-52:]
        rows.append(dict(id=sid, title=s["title"], prev=prev, **rec))
        if v["status"] != prev:
            r.warn(f"{sid} moved from {prev} to {v['status']}")
    r.data["review"] = rows
    r.data["review_note"] = (f"Re-tested on the last {look} trading days of today's stock list "
                             f"(today's members only, so results lean optimistic). Edge = average trade "
                             f"minus a random-entry trade with the same exit.")


def run(cfg, feats: dict, journal_stats: dict, weekly: bool) -> tuple[Report, dict]:
    r = Report("Strategy Builder")
    ros = roster(cfg)
    import_lab(cfg, ros, r)
    if weekly or not any(v.get("history") for v in ros.values()):
        review(cfg, feats, ros, journal_stats, r)
    write_json("strategies.json", ros)
    act = tradable(cfg, ros)
    r.data["roster"] = {k: dict(status=v["status"], last=(v["history"][-1] if v["history"] else None),
                                **{x: STRATEGIES[k][x] for x in ("title", "rule", "exit", "backtest")})
                        for k, v in ros.items() if k in STRATEGIES}
    r.data["tradable"] = act
    r.summary = f"Trading with {', '.join(act) or 'no strategy'}; " + \
        ", ".join(f"{k} {v['status']}" for k, v in ros.items() if k not in act)
    if not act:
        r.warn("No strategy is active, so the scanner can't buy")
    return r, ros
