"""Shared plumbing: config, state files, the Report every agent returns, Telegram."""
from __future__ import annotations

import datetime as dt
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11
    import tomli as tomllib

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "state"
LOGS = ROOT / "logs"
NY = ZoneInfo("America/New_York")


def load_config(root: Path = ROOT) -> dict:
    cfg = tomllib.loads((root / "settings.toml").read_text(encoding="utf-8"))
    sec = {}
    p = root / "secrets.toml"
    if p.exists():
        sec = tomllib.loads(p.read_text(encoding="utf-8"))
    for k in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "SEC_USER_AGENT", "GITHUB_TOKEN"):
        if os.environ.get(k):
            sec[k.lower()] = os.environ[k]
    cfg["secrets"] = sec
    cfg["themes"] = {t: theme for theme, ts in cfg.get("watchlist", {}).items() for t in ts}
    return cfg


def read_json(name: str, default):
    p = STATE / name
    if not p.exists():
        return default
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        bad = p.with_suffix(p.suffix + ".corrupt")
        p.replace(bad)
        return default


def write_json(name: str, obj) -> None:
    STATE.mkdir(parents=True, exist_ok=True)
    p = STATE / name
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1, default=str), encoding="utf-8")
    tmp.replace(p)


@dataclass
class Report:
    """What every agent hands to the Project Manager."""
    agent: str
    status: str = "ok"            # ok | warn | fail
    summary: str = ""
    data: dict = field(default_factory=dict)
    issues: list = field(default_factory=list)

    def warn(self, msg: str) -> None:
        self.issues.append(msg)
        if self.status == "ok":
            self.status = "warn"

    def fail(self, msg: str) -> None:
        self.issues.append(msg)
        self.status = "fail"


def now_local(cfg) -> dt.datetime:
    return dt.datetime.now(ZoneInfo(cfg["report"]["timezone"]))


def expected_last_session(now: dt.datetime | None = None) -> dt.date:
    """Most recent US weekday whose regular session has closed (holidays not known)."""
    n = (now or dt.datetime.now(NY)).astimezone(NY)
    d = n.date() if n.time() >= dt.time(16, 30) else n.date() - dt.timedelta(days=1)
    while d.weekday() >= 5:
        d -= dt.timedelta(days=1)
    return d


def telegram_send(cfg, text: str) -> tuple[bool, str]:
    import requests
    tok, chat = cfg["secrets"].get("telegram_bot_token"), cfg["secrets"].get("telegram_chat_id")
    if not tok or not chat:
        return False, "Telegram token or chat id missing in secrets.toml"
    chunks, cur = [], ""
    for line in text.split("\n"):
        if len(cur) + len(line) > 3800:
            chunks.append(cur)
            cur = ""
        cur += line + "\n"
    chunks.append(cur)
    for c in chunks:
        try:
            r = requests.post(f"https://api.telegram.org/bot{tok}/sendMessage",
                              data=dict(chat_id=chat, text=c, parse_mode="HTML",
                                        disable_web_page_preview="true"), timeout=30)
            if r.status_code != 200:
                return False, f"Telegram HTTP {r.status_code}: {r.text[:200]}"
        except Exception as e:  # network error
            return False, f"Telegram error: {e}"
    return True, "sent"


def telegram_send_file(cfg, path: Path, caption: str = "") -> tuple[bool, str]:
    import requests
    tok, chat = cfg["secrets"].get("telegram_bot_token"), cfg["secrets"].get("telegram_chat_id")
    if not tok or not chat:
        return False, "Telegram not configured"
    try:
        with open(path, "rb") as fh:
            r = requests.post(f"https://api.telegram.org/bot{tok}/sendDocument",
                              data=dict(chat_id=chat, caption=caption), files=dict(document=fh), timeout=60)
        return r.status_code == 200, f"HTTP {r.status_code}"
    except Exception as e:
        return False, str(e)


def esc(s) -> str:
    """Escape text for Telegram HTML."""
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
