"""Signal Scanner agent: runs the active strategies on the last completed US session.

Outputs
  * candidates: stocks where a tradable strategy fired today (buy at next open)
  * watch: stocks in an uptrend within 3% of their 50-day high, i.e. one good
    volume day away from triggering, with the exact trigger levels
"""
from __future__ import annotations

from .common import Report
from .signals import STRATEGIES, indicators, reason_text


def build_features(prices: dict) -> dict:
    spy = prices["SPY"].Close
    spy_up = spy > spy.rolling(200).mean()
    return {t: indicators(df, spy, spy_up) for t, df in prices.items() if len(df) >= 60}


def regime(prices: dict) -> dict:
    spy = prices["SPY"].Close
    s200, s50 = spy.rolling(200).mean(), spy.rolling(50).mean()
    q = prices.get("QQQ")
    out = dict(date=str(spy.index[-1].date()), spy=float(spy.iloc[-1]), spy_sma200=float(s200.iloc[-1]),
               spy_sma50=float(s50.iloc[-1]), spy_up=bool(spy.iloc[-1] > s200.iloc[-1]),
               spy_1d=float(spy.pct_change().iloc[-1]), spy_vs200=float(spy.iloc[-1] / s200.iloc[-1] - 1))
    up_prev = spy.iloc[-2] > s200.iloc[-2]
    out["crossed"] = "below" if (up_prev and not out["spy_up"]) else ("above" if (not up_prev and out["spy_up"]) else "")
    if q is not None:
        out["qqq"] = float(q.Close.iloc[-1])
        out["qqq_1d"] = float(q.Close.pct_change().iloc[-1])
    return out


def run(cfg, feats: dict, tradable: list[str]) -> Report:
    r = Report("Signal Scanner")
    sc = cfg["scanner"]
    day = feats["SPY"].index[-1]
    cands, watch, cand_watch = [], [], []
    skip = {"SPY", "QQQ"}
    for t, f in feats.items():
        if t in skip or f.index[-1] != day or len(f) < 210:
            continue
        row = f.iloc[-1]
        if not (row.close >= sc["min_price"] and row.dollar_vol >= sc["min_dollar_volume"]):
            continue
        theme = cfg["themes"].get(t, "other (S&P 500)")
        for sid in STRATEGIES:
            hit = bool(STRATEGIES[sid]["signal"](f.iloc[-5:]).fillna(False).iloc[-1])
            if not hit:
                continue
            rec = dict(ticker=t, strategy=sid, theme=theme, close=float(row.close), volr=float(row.volr),
                       prior_hi50=float(row.prior_hi50), sma50=float(row.sma50), sma200=float(row.sma200),
                       atr=float(row.atr), rs63=float(row.rs63) if row.rs63 == row.rs63 else None,
                       reason=reason_text(sid, row), exit=STRATEGIES[sid]["exit"])
            (cands if sid in tradable else cand_watch).append(rec)
        if bool(row.trend) and row.prior_hi50 > 0 and -0.03 <= row.close / row.prior_hi50 - 1 <= 0:
            watch.append(dict(ticker=t, theme=theme, close=float(row.close), trigger=float(row.prior_hi50),
                              vol_needed=float(1.5 * row.vol_avg50), volr=float(row.volr),
                              rs63=float(row.rs63) if row.rs63 == row.rs63 else -9,
                              gap_pct=float(row.prior_hi50 / row.close - 1)))
    key = lambda x: -(x["rs63"] if x.get("rs63") is not None else -9)
    # one entry per ticker: keep the strategy listed first in settings
    order = {s: i for i, s in enumerate(tradable)}
    best: dict[str, dict] = {}
    for c in sorted(cands, key=lambda c: order.get(c["strategy"], 99)):
        if c["ticker"] in best:
            best[c["ticker"]]["also"] = best[c["ticker"]].get("also", []) + [c["strategy"]]
        else:
            best[c["ticker"]] = c
    r.data["date"] = str(day.date())
    r.data["candidates"] = sorted(best.values(), key=key)
    r.data["candidate_strategy_hits"] = sorted(cand_watch, key=key)[:10]
    r.data["watch"] = sorted(watch, key=key)[:12]
    r.data["scanned"] = sum(1 for t, f in feats.items() if f.index[-1] == day) - 2
    r.summary = (f"Scanned {r.data['scanned']} stocks for {day.date()}: {len(best)} buy signals, "
                 f"{len(watch)} near a trigger")
    return r
