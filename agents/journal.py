"""Trade Journal agent: one CSV row per event, with the reason behind it.

state/journal.csv columns: date, event, ticker, strategy, price, shares, stop,
ret_pct, pnl, reason, context. Events: ORDER, OPEN, CLOSE, SKIP, REJECT.
The Strategy Builder reads live results per strategy from here.
"""
from __future__ import annotations

import csv

from .common import STATE, Report

COLS = ["date", "event", "ticker", "strategy", "price", "shares", "stop", "ret_pct", "pnl", "reason", "context"]
PATH = STATE / "journal.csv"


class Journal:
    def __init__(self):
        self.rows: list[dict] = []

    def log(self, **kw) -> None:
        row = {c: kw.get(c, "") for c in COLS}
        for c in ("price", "shares", "stop", "pnl"):
            if isinstance(row[c], float):
                row[c] = round(row[c], 4)
        if isinstance(row["ret_pct"], float):
            row["ret_pct"] = round(row["ret_pct"], 2)
        self.rows.append(row)

    def save(self) -> None:
        STATE.mkdir(parents=True, exist_ok=True)
        new = not PATH.exists()
        with open(PATH, "a", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, COLS)
            if new:
                w.writeheader()
            w.writerows(self.rows)


def read_all() -> list[dict]:
    if not PATH.exists():
        return []
    with open(PATH, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def stats() -> dict:
    """Live closed-trade stats per strategy (returns as fractions)."""
    out: dict[str, dict] = {}
    for r in read_all():
        if r["event"] != "CLOSE" or not r["ret_pct"]:
            continue
        s = out.setdefault(r["strategy"], dict(rets=[]))
        s["rets"].append(float(r["ret_pct"]) / 100)
    for s in out.values():
        rets = s.pop("rets")
        s.update(n=len(rets), avg=sum(rets) / len(rets), win=sum(x > 0 for x in rets) / len(rets))
    return out


def report(j: Journal) -> Report:
    r = Report("Journal")
    r.data["today"] = j.rows
    allr = read_all() + j.rows
    r.data["recent"] = [x for x in allr if x["event"] in ("OPEN", "CLOSE", "SKIP")][-25:][::-1]
    st = stats()
    r.data["stats"] = st
    n = sum(s["n"] for s in st.values())
    r.summary = f"{len(j.rows)} entries today; {n} closed paper trades so far"
    return r
