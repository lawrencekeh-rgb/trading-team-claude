"""Execution agent (paper mode).

* Approved buys become pending orders: buy at the next US open, then place a
  stop order at fill x (1 - stop_loss_pct).
* On the next run it fills them at that day's real opening price, unless the
  stock gapped up more than max_gap_chase_pct (then the buy is skipped).
* Live order placement on moomoo is deliberately not built. Every ticket in
  the Telegram message is something you can enter by hand if you choose.
"""
from __future__ import annotations

import math

import pandas as pd

from .common import Report, read_json, write_json


def load_book(cfg) -> dict:
    b = read_json("book.json", None)
    if b is None:
        a = cfg["account"]
        sat = a["capital_usd"] * (100 - a["core_pct"]) / 100
        b = dict(cash=sat, start=sat, peak=sat, positions=[], pending=[], equity=[], started=None)
    return b


def save_book(book) -> None:
    write_json("book.json", book)


def fill_pending(cfg, book, feats, journal, r: Report) -> None:
    rk = cfg["risk"]
    slip, fee = rk["slippage_pct"] / 100, rk["fee_per_order"]
    keep = []
    for o in book["pending"]:
        f = feats.get(o["ticker"])
        sd = pd.Timestamp(o["signal_date"])
        after = f[f.index > sd] if f is not None else None
        if after is None or after.empty:
            if f is not None and (f.index[-1] - sd).days > 7 or f is None:
                journal.log(date=o["signal_date"], event="SKIP", ticker=o["ticker"], strategy=o["strategy"],
                            reason="no price data after the signal; order cancelled")
            else:
                keep.append(o)
            continue
        d, bar = after.index[0], after.iloc[0]
        op = float(bar.open)
        if op > o["signal_close"] * (1 + rk["max_gap_chase_pct"] / 100):
            journal.log(date=str(d.date()), event="SKIP", ticker=o["ticker"], strategy=o["strategy"], price=op,
                        reason=f"opened {op / o['signal_close'] - 1:+.1%} above the signal close; not chasing")
            r.data.setdefault("skipped", []).append(o["ticker"])
            continue
        px = op * (1 + slip)
        size = min(o["size"], book["cash"] - fee)
        shares = size / px
        if not cfg["account"].get("fractional_shares", True):
            shares = math.floor(shares)
        if shares <= 0 or size <= 0:
            journal.log(date=str(d.date()), event="SKIP", ticker=o["ticker"], strategy=o["strategy"],
                        reason="not enough cash at fill time")
            continue
        book["cash"] -= shares * px + fee
        stop = px * (1 - rk["stop_loss_pct"] / 100)
        pos = dict(ticker=o["ticker"], strategy=o["strategy"], theme=o["theme"], exit=o["exit"],
                   entry_date=str(d.date()), entry_price=px, shares=shares, stop=stop, high_close=px,
                   last_date=o["signal_date"], reason=o["reason"], context=o.get("context", ""))
        book["positions"].append(pos)
        journal.log(date=str(d.date()), event="OPEN", ticker=o["ticker"], strategy=o["strategy"], price=px,
                    shares=shares, stop=stop, reason=o["reason"], context=o.get("context", ""))
        r.data.setdefault("filled", []).append(o["ticker"])
    book["pending"] = keep


def place_orders(cfg, book, approved: list[dict], signal_date: str, journal, r: Report) -> None:
    for a in approved:
        book["pending"].append(dict(ticker=a["ticker"], strategy=a["strategy"], theme=a["theme"], exit=a["exit"],
                                    signal_date=signal_date, signal_close=a["close"], size=a["size"],
                                    reason=a["reason"], context=a.get("context", "")))
        journal.log(date=signal_date, event="ORDER", ticker=a["ticker"], strategy=a["strategy"], price=a["close"],
                    shares=a["shares_est"], stop=a["stop_est"], reason=a["reason"], context=a.get("context", ""))
    r.data["orders"] = approved


def run(cfg, book, feats, journal) -> Report:
    r = Report("Execution")
    if cfg["account"].get("mode") != "paper":
        r.fail("Live mode is not built; nothing was executed")
        return r
    fill_pending(cfg, book, feats, journal, r)
    r.summary = (f"Paper fills: {', '.join(r.data.get('filled', [])) or 'none'}"
                 + (f"; skipped (gapped up): {', '.join(r.data['skipped'])}" if r.data.get("skipped") else ""))
    return r
