"""Indicators, strategy definitions and the trade simulator shared by the agents.

The rules match strategy_lab/longrun.py exactly, so live paper results can be
compared with the 2000-to-now backtest.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def indicators(df: pd.DataFrame, spy_close: pd.Series, spy_up: pd.Series) -> pd.DataFrame:
    O, H, L, C, V = df.Open, df.High, df.Low, df.Close, df.Volume
    pc = C.shift()
    f = pd.DataFrame({"open": O, "high": H, "low": L, "close": C, "volume": V}, index=df.index)
    f["sma50"] = C.rolling(50).mean()
    f["sma200"] = C.rolling(200).mean()
    f["vol_avg50"] = V.rolling(50).mean()
    f["volr"] = V / f.vol_avg50
    f["prior_hi50"] = H.rolling(50).max().shift(1)
    tr = pd.concat([H - L, (H - pc).abs(), (L - pc).abs()], axis=1).max(axis=1)
    f["atr"] = tr.ewm(alpha=1 / 14, adjust=False).mean()
    f["dollar_vol"] = (C * V).rolling(20).mean()
    spy = spy_close.reindex(df.index).ffill()
    f["rs63"] = C.pct_change(63, fill_method=None) - spy.pct_change(63, fill_method=None)
    f["spy_up"] = spy_up.reindex(df.index).ffill().fillna(False).astype(bool)
    gap = (O / pc - 1 > 0.05) & (f.volr > 2) & (C > O)
    f["gap5"] = gap.astype(float).rolling(5).max() > 0
    f["trend"] = (C > f.sma50) & (f.sma50 > f.sma200)
    return f


# exit modes: "SMA50" = sell next open after a close below the 50-day average
#             "TRAIL" = sell next open after a close 3xATR below the highest close since entry
# every mode also carries a real stop order at fill x (1 - stop)
STRATEGIES = {
    "G024R": dict(
        title="Volume breakout in an up-market",
        rule="Close breaks the prior 50-day high on volume >= 1.5x average, price above its 200-day, "
             "and SPY above its 200-day",
        exit="SMA50",
        backtest="2000-now, S&P 500: 4.6%/yr at US$100k, max drawdown -38% (SPY: 8.1%/yr, -55%). "
                 "Lost 16% in the dot-com crash and 7% in 2008.",
        default_status="active",
        signal=lambda f: (f.volr >= 1.5) & (f.close > f.prior_hi50) & (f.close > f.sma200) & f.spy_up,
    ),
    "C02": dict(
        title="Big-volume 50-day breakout",
        rule="Close breaks the prior 50-day high on volume >= 2.5x average, in an uptrend "
             "(close > 50-day > 200-day)",
        exit="TRAIL",
        backtest="2000-now, S&P 500: 5.1%/yr at US$100k, max drawdown -42%.",
        default_status="active",
        signal=lambda f: (f.close > f.prior_hi50) & (f.volr >= 2.5) & f.trend,
    ),
    "G176": dict(
        title="Gap-up in an uptrend",
        rule="Uptrend (close > 50-day > 200-day) and a gap up >5% on 2x volume within the last 5 days",
        exit="SMA50",
        backtest="2000-now, S&P 500: 3.9%/yr at US$100k, max drawdown -32%.",
        default_status="candidate",
        signal=lambda f: f.trend & f.gap5,
    ),
}


def reason_text(sid: str, row) -> str:
    base = (f"closed ${row.close:.2f}, above its 50-day high ${row.prior_hi50:.2f} "
            f"on {row.volr:.1f}x normal volume")
    if sid == "G176":
        base = f"uptrend with a recent >5% gap up on heavy volume, closed ${row.close:.2f}"
    rs = f"; beat SPY by {row.rs63*100:+.0f}% over 3 months" if row.rs63 == row.rs63 else ""
    return base + rs


def simulate(f: pd.DataFrame, sig: np.ndarray, exit_mode: str, stop: float, cost: float,
             start: int = 0) -> list[float]:
    """Trade returns for one ticker, same mechanics as longrun.sim (entry next open)."""
    o, l, c = f.open.values, f.low.values, f.close.values
    s50, atr = f.sma50.values, f.atr.values
    n, out, i = len(c), [], max(start, 0)
    while i < n - 2:
        if not sig[i]:
            i += 1
            continue
        e = i + 1
        ep = o[e]
        if not ep > 0:
            i += 1
            continue
        sp, hi, j, xi, xp = ep * (1 - stop), c[e], e, -1, 0.0
        while j < n:
            if l[j] <= sp:
                xi, xp = j, (min(o[j], sp) if j > e else sp)
                break
            hi = max(hi, c[j])
            out_ = (j > e and c[j] < s50[j]) if exit_mode == "SMA50" else (c[j] < hi - 3 * atr[j])
            if out_ and j + 1 < n:
                xi, xp = j + 1, o[j + 1]
                break
            j += 1
        if xi < 0:
            break                      # still open: not counted
        out.append(xp / ep - 1 - cost)
        i = xi + 1
    return out
