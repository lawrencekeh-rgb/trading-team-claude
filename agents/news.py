"""News & Events agent.

Free sources only:
  * market headlines: CNBC / MarketWatch RSS (settings.toml [news].market_feeds)
  * stock headlines: Yahoo Finance RSS per ticker
  * next earnings date: yfinance
  * SEC EDGAR filings: offerings (S-1, S-3, 424B*), unregistered share sales (8-K 3.02),
    restatements (8-K 4.02), auditor change (8-K 4.01)

It blocks buys near earnings or after a dilution / accounting red flag, and
flags upcoming events for stocks you already hold.
"""
from __future__ import annotations

import datetime as dt
import re
import xml.etree.ElementTree as ET

from .common import STATE, Report, read_json, write_json

NEG = re.compile(r"\b(offering|dilut|lawsuit|sued|probe|investigat|subpoena|downgrad|cuts? (guidance|outlook|forecast)|"
                 r"miss(es|ed)? (estimates|expectations)|recall|bankrupt|delist|short seller|short report|"
                 r"fraud|restat|halt(ed)?|plunge|warns?)\b", re.I)
POS = re.compile(r"\b(upgrad|raises? (guidance|outlook|forecast)|beats?|record (revenue|quarter)|contract|"
                 r"partnership|approv|buyback|repurchase|acquir|wins?|award)\w*", re.I)
MACRO = re.compile(r"\b(fed|fomc|powell|rate cut|rate hike|inflation|cpi|pce|jobs report|payrolls|tariff|"
                   r"recession|treasury|yields?|shutdown|nvidia earnings|opec|china)\b", re.I)
RED_FORMS = {"S-1": "share offering registration (S-1)", "S-3": "shelf offering registration (S-3)",
             "424B3": "offering prospectus (424B3)", "424B4": "offering prospectus (424B4)",
             "424B5": "offering prospectus (424B5)", "S-1/A": "offering registration (S-1/A)"}
RED_8K = {"3.02": "unregistered share sale (dilution)", "4.02": "past financials no longer reliable",
          "4.01": "auditor change"}
UA_GENERIC = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"


def _rss(url: str, n: int = 10) -> list[dict]:
    import requests
    try:
        r = requests.get(url, timeout=15, headers={"User-Agent": UA_GENERIC})
        r.raise_for_status()
        root = ET.fromstring(r.content)
    except Exception:
        return []
    out = []
    for it in root.iter("item"):
        t = (it.findtext("title") or "").strip()
        if t:
            out.append(dict(title=t, link=(it.findtext("link") or "").strip(),
                            date=(it.findtext("pubDate") or "").strip()))
        if len(out) >= n:
            break
    return out


def tone(title: str) -> str:
    if NEG.search(title):
        return "neg"
    if POS.search(title):
        return "pos"
    return ""


def market_headlines(cfg) -> list[dict]:
    seen, out = set(), []
    for url in cfg["news"]["market_feeds"]:
        for h in _rss(url, 25):
            k = h["title"].lower()[:60]
            if k in seen:
                continue
            seen.add(k)
            h["macro"] = bool(MACRO.search(h["title"]))
            out.append(h)
    out.sort(key=lambda h: not h["macro"])
    return out[:8]


def stock_headlines(ticker: str, n: int) -> list[dict]:
    hs = _rss(f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={ticker}&region=US&lang=en-US", n * 3)
    for h in hs:
        h["tone"] = tone(h["title"])
    return hs[:n]


def next_earnings(ticker: str) -> dt.date | None:
    import yfinance as yf
    today = dt.date.today()
    try:
        cal = yf.Ticker(ticker).calendar
        ds = cal.get("Earnings Date") if isinstance(cal, dict) else None
        ds = [d for d in (ds or []) if isinstance(d, dt.date) and d >= today]
        if ds:
            return min(ds)
    except Exception:
        pass
    try:
        e = yf.Ticker(ticker).get_earnings_dates(limit=8)
        if e is not None and len(e):
            fut = [d.date() for d in e.index if d.date() >= today]
            if fut:
                return min(fut)
    except Exception:
        pass
    return None


def _cik_map(ua: str) -> dict:
    import requests
    m = read_json("sec_cik.json", {})
    if m and (dt.datetime.now().timestamp() - (STATE / "sec_cik.json").stat().st_mtime) < 7 * 86400:
        return m
    try:
        r = requests.get("https://www.sec.gov/files/company_tickers.json", timeout=30, headers={"User-Agent": ua})
        r.raise_for_status()
        m = {v["ticker"].upper(): int(v["cik_str"]) for v in r.json().values()}
        write_json("sec_cik.json", m)
    except Exception:
        pass
    return m


def sec_red_flags(ticker: str, ua: str, days: int, cik_map: dict) -> list[dict]:
    import requests
    cik = cik_map.get(ticker.upper().replace("-", "."), cik_map.get(ticker.upper()))
    if not cik:
        return []
    try:
        r = requests.get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", timeout=20,
                         headers={"User-Agent": ua})
        r.raise_for_status()
        rec = r.json()["filings"]["recent"]
    except Exception:
        return []
    since = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    out = []
    for form, d, items, acc in zip(rec["form"], rec["filingDate"], rec.get("items", [""] * len(rec["form"])),
                                   rec["accessionNumber"]):
        if d < since:
            break
        link = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/"
        if form in RED_FORMS:
            out.append(dict(date=d, what=RED_FORMS[form], link=link))
        elif form == "8-K":
            for code, what in RED_8K.items():
                if code in (items or ""):
                    out.append(dict(date=d, what=f"8-K: {what}", link=link))
    return out


def run(cfg, tickers_to_check: list[str], held: list[str]) -> Report:
    r = Report("News & Events")
    ncfg, rcfg = cfg["news"], cfg["risk"]
    r.data["market"] = market_headlines(cfg)
    if not r.data["market"]:
        r.warn("Market news feeds returned nothing")
    ua = cfg["secrets"].get("sec_user_agent", "")
    cik = _cik_map(ua) if ua else {}
    today = dt.date.today()
    per = {}
    for t in dict.fromkeys(tickers_to_check + held):
        info = dict(headlines=stock_headlines(t, ncfg["headlines_per_stock"]), blocks=[], notes=[])
        ed = next_earnings(t)
        info["earnings"] = str(ed) if ed else None
        if ed:
            bdays = sum(1 for k in range(1, (ed - today).days + 1)
                        if (today + dt.timedelta(days=k)).weekday() < 5)
            info["earnings_in_days"] = bdays
            if bdays <= rcfg["earnings_blackout_days"]:
                info["blocks"].append(f"earnings on {ed} ({bdays} trading days)")
        else:
            info["notes"].append("earnings date unknown")
        if ua:
            flags = sec_red_flags(t, ua, ncfg["filing_lookback_days"], cik)
            info["filings"] = flags
            for fl in flags:
                info["blocks"].append(f"SEC {fl['what']} filed {fl['date']}")
        neg = [h for h in info["headlines"] if h["tone"] == "neg"]
        if neg:
            info["notes"].append(f"negative headline: {neg[0]['title'][:90]}")
        per[t] = info
    r.data["stocks"] = per
    held_events = [f"{t}: earnings {per[t]['earnings']}" for t in held
                   if per.get(t, {}).get("earnings_in_days", 99) <= 3]
    r.data["held_events"] = held_events
    macro = [h["title"] for h in r.data["market"] if h["macro"]][:3]
    r.summary = (f"Checked {len(per)} stocks; {sum(1 for v in per.values() if v['blocks'])} blocked by events. "
                 + (f"Macro: {macro[0]}" if macro else ""))
    return r
