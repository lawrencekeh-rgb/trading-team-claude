"""Morning run of the Trading Team (Project Manager + 9 agents).

  python run_daily.py                 full run: Telegram + dashboard, saves state
  python run_daily.py --no-telegram   print the message instead of sending it
  python run_daily.py --dry-run       nothing saved, nothing sent (safe test)
  python run_daily.py --weekly        force the weekly strategy review + summary
  python run_daily.py --test-telegram send one test message and stop
"""
import argparse
import sys

from agents.common import LOGS, load_config, telegram_send
from agents.pm import safe_run

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-telegram", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--weekly", action="store_true")
    ap.add_argument("--fresh-data", action="store_true", help="ignore today's cached prices")
    ap.add_argument("--test-telegram", action="store_true")
    a = ap.parse_args()
    cfg = load_config()
    LOGS.mkdir(exist_ok=True)
    if a.test_telegram:
        print(telegram_send(cfg, "✅ Trading Team test message: Telegram works."))
        return
    send = not (a.no_telegram or a.dry_run)
    D = safe_run(cfg, send=send, weekly=True if a.weekly else None, save=not a.dry_run,
                 use_cache=not a.fresh_data)
    if "error" in D:
        print("STOPPED:", D["error"])
        sys.exit(1)
    print(D["telegram_text"])
    print("\nAgent reports:")
    for r in D["reports"]:
        print(f"  [{r.status:4}] {r.agent}: {r.summary}")
        for i in r.issues:
            print(f"         - {i}")


if __name__ == "__main__":
    main()
