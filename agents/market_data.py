"""Daily price download (yfinance), cached once per session date."""
from __future__ import annotations

import datetime as dt
import pickle

import pandas as pd

from .common import STATE

SP500_URL = "https://raw.githubusercontent.com/fja05680/sp500/master/sp500_ticker_start_end.csv"


def sp500_members() -> list[str]:
    """Current S&P 500 members, refreshed weekly."""
    import requests
    p = STATE / "sp500.csv"
    if not p.exists() or (dt.datetime.now().timestamp() - p.stat().st_mtime) > 7 * 86400:
        try:
            r = requests.get(SP500_URL, timeout=30)
            r.raise_for_status()
            STATE.mkdir(parents=True, exist_ok=True)
            p.write_bytes(r.content)
        except Exception:
            if not p.exists():
                return []
    d = pd.read_csv(p)
    return sorted(d[d.end_date.isna()].ticker.str.replace(".", "-", regex=False).unique())


def universe(cfg) -> list[str]:
    tick = set(cfg["themes"])
    if cfg["scanner"].get("include_sp500"):
        tick |= set(sp500_members())
    return sorted(tick)


def download(tickers: list[str], period: str = "2y", use_cache: bool = True) -> dict[str, pd.DataFrame]:
    """Returns {ticker: OHLCV DataFrame}. Always includes SPY and QQQ."""
    import yfinance as yf
    want = sorted(set(tickers) | {"SPY", "QQQ"})
    cache = STATE / "prices.pkl"
    if use_cache and cache.exists():
        try:
            c = pickle.loads(cache.read_bytes())
            age_h = (dt.datetime.now() - c["at"]).total_seconds() / 3600
            if age_h < 6 and set(want) <= set(c["asked"]):
                return {t: c["data"][t] for t in want if t in c["data"]}
        except Exception:
            pass
    out: dict[str, pd.DataFrame] = {}
    for i in range(0, len(want), 100):
        batch = want[i:i + 100]
        try:
            raw = yf.download(batch, period=period, auto_adjust=True, progress=False,
                              group_by="ticker", threads=True)
        except Exception:
            continue
        for t in batch:
            try:
                df = raw[t] if isinstance(raw.columns, pd.MultiIndex) else raw
                df = df.dropna(subset=["Close"])
                df = df[df.Volume > 0][["Open", "High", "Low", "Close", "Volume"]].astype(float)
            except Exception:
                continue
            if len(df) >= 60:
                df.index = pd.DatetimeIndex(df.index).tz_localize(None).normalize()
                out[t] = df
    STATE.mkdir(parents=True, exist_ok=True)
    cache.write_bytes(pickle.dumps(dict(at=dt.datetime.now(), asked=want, data=out)))
    return out
