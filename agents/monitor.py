"""Position Monitor agent: walks every open paper position through each new daily bar.

Per bar, in this order (same as the backtest):
  1. an exit flagged yesterday is sold at today's open
  2. the stop order: if the low touches the stop, sold at the stop (or the open if it gapped below)
  3. exit rule on the close -> sell at the next open
       SMA50: close below the 50-day average (not on the entry day)
       TRAIL: close more than 3x ATR below the highest close since entry
"""
from __future__ import annotations

import pandas as pd

from .common import Report


def _close(cfg, book, p, date, px_raw, why, journal, closed):
    rk = cfg["risk"]
    px = px_raw * (1 - rk["slippage_pct"] / 100)
    book["cash"] += p["shares"] * px - rk["fee_per_order"]
    cost_in = p["shares"] * p["entry_price"] + rk["fee_per_order"]
    pnl = p["shares"] * px - rk["fee_per_order"] - cost_in
    ret = pnl / cost_in * 100
    journal.log(date=str(date.date()), event="CLOSE", ticker=p["ticker"], strategy=p["strategy"], price=px,
                shares=p["shares"], stop=p["stop"], ret_pct=ret, pnl=pnl, reason=why,
                context=f"held since {p['entry_date']}")
    closed.append(dict(ticker=p["ticker"], strategy=p["strategy"], date=str(date.date()), price=px,
                       ret_pct=ret, pnl=pnl, reason=why))


def run(cfg, book, feats, journal) -> Report:
    r = Report("Position Monitor")
    keep, closed = [], []
    for p in book["positions"]:
        f = feats.get(p["ticker"])
        if f is None:
            r.warn(f"No data for held stock {p['ticker']}; check it manually")
            keep.append(p)
            continue
        entry = pd.Timestamp(p["entry_date"])
        done = False
        for d, b in f[f.index > pd.Timestamp(p["last_date"])].iterrows():
            if p.get("exit_pending"):
                _close(cfg, book, p, d, float(b.open), p["exit_reason"], journal, closed)
                done = True
                break
            if b.low <= p["stop"]:
                px = p["stop"] if d == entry else min(float(b.open), p["stop"])
                _close(cfg, book, p, d, px, f"stop-loss hit (-{cfg['risk']['stop_loss_pct']}%)", journal, closed)
                done = True
                break
            p["high_close"] = max(p["high_close"], float(b.close))
            if p["exit"] == "SMA50" and d > entry and b.close < b.sma50:
                p["exit_pending"], p["exit_reason"] = True, f"closed ${b.close:.2f} below its 50-day average ${b.sma50:.2f}"
            elif p["exit"] == "TRAIL" and b.close < p["high_close"] - 3 * b.atr:
                p["exit_pending"], p["exit_reason"] = True, (f"closed ${b.close:.2f}, more than 3x ATR below its best "
                                                            f"close ${p['high_close']:.2f}")
            p["last_date"] = str(d.date())
        if done:
            continue
        last = f.iloc[-1]
        p["last_close"] = float(last.close)
        p["unreal_pct"] = (last.close / p["entry_price"] - 1) * 100
        p["exit_line"] = float(last.sma50) if p["exit"] == "SMA50" else float(p["high_close"] - 3 * last.atr)
        p["exit_line_label"] = "50-day average" if p["exit"] == "SMA50" else "3xATR trailing line"
        p["days_held"] = int((f.index > entry).sum()) + 1
        keep.append(p)
    book["positions"] = keep
    r.data["closed"] = closed
    r.data["sell_next_open"] = [p for p in keep if p.get("exit_pending")]
    r.summary = (f"{len(keep)} open positions; closed today: "
                 f"{', '.join(c['ticker'] for c in closed) or 'none'}; "
                 f"sell at next open: {', '.join(p['ticker'] for p in r.data['sell_next_open']) or 'none'}")
    return r
