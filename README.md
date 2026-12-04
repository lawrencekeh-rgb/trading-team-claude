# Trading Team: a Project Manager agent and 9 specialist agents

Every US trading day, the team scans the market after the close and the Project
Manager (PM) sends you one Telegram message at about 7:00 AM Singapore time and
updates the dashboard. It says:

1. **What to buy**, with the reason, the size, and the price above which to skip it
2. **When to buy and sell**: buys and sells happen at the next US open (9:30 PM or
   10:30 PM SGT). Every buy comes with a **stop order at −8%**, and every holding shows
   its current sell line
3. **The morning Telegram update**
4. **The dashboard page** (`dashboard/index.html`, optionally on GitHub Pages)

It starts in **paper mode**: it tracks a pretend US$500 satellite account using real
prices. It never places real orders. You can copy any ticket into moomoo by hand.

## The team

```
                          Project Manager (pm.py)
                                    |
  Health Monitor -> Strategy Builder -> Execution (fills) -> Position Monitor
  -> Signal Scanner -> News & Events -> Risk Manager -> Execution (orders)
  -> Journal -> Reporting (Telegram + dashboard)
```

| Agent | File | Job |
|---|---|---|
| Project Manager | `agents/pm.py` | Runs the team in order, combines their reports into one decision. If a critical check fails, no new buys that day. |
| Strategy Builder | `agents/strategy.py` | Keeps the strategy list. Every Saturday it re-tests each strategy on the last year against random entries, and moves weak ones to probation, then retired. New ideas come from `strategy_lab.py`. |
| News & Events | `agents/news.py` | CNBC/MarketWatch market headlines, Yahoo headlines per stock, next earnings date, SEC filings (share offerings, dilution, restatements). Blocks buys within 5 trading days of earnings or after a dilution filing. |
| Signal Scanner | `agents/scanner.py` | Runs the active strategies on the S&P 500 + your theme watchlist. Also lists stocks one strong day from a signal, with the exact trigger price and volume. |
| Risk Manager | `agents/risk.py` | Plain-code rules (no AI): max 5 stocks, max 2 per theme, max 2 new buys a day, −8% stop, risk ≤2% of capital per trade, fee check, **halt all buys if the satellite falls 15% from its peak**, no buys while SPY is below its 200-day. |
| Execution | `agents/execution.py` | Paper mode: fills orders at the next day's real open, skips a buy that gaps up >3%. Live trading is deliberately not built. |
| Position Monitor | `agents/monitor.py` | Checks each holding every day: stop hit, close below the 50-day (G024R), or 3×ATR trailing exit (C02). |
| Journal | `agents/journal.py` | `state/journal.csv`: every order, fill, close, skip and rejection with its reason. Live results feed the Strategy Builder. |
| Reporting | `agents/reporting.py` | Telegram message (plus a weekly summary on Saturdays) and the dashboard. |
| Health Monitor | `agents/health.py` | Data downloaded and up to date, Telegram working, last run finished, manual kill switch. |

## Strategies in use

From the 2000-to-now backtest (`strategy_lab/longrun.py`):

| ID | Rule | Sell rule | 2000–now at US$100k |
|---|---|---|---|
| G024R (active) | Close breaks the 50-day high on ≥1.5× volume, above the 200-day, SPY above its 200-day | Close below the 50-day, or −8% stop | 4.6%/yr, max drawdown −38% |
| C02 (active) | Close breaks the 50-day high on ≥2.5× volume, in an uptrend | 3×ATR trailing, or −8% stop | 5.1%/yr, max drawdown −42% |
| G176 (candidate, watch only) | Uptrend plus a >5% gap up on 2× volume in the last 5 days | Close below the 50-day, or −8% stop | 3.9%/yr, max drawdown −32% |

None of these beat holding SPY (8.1%/yr) over 2000–now, but they lost far less in
crashes. That is why the plan is **80% core in SPY/QQQ, 20% satellite**, and the
satellite starts on paper.

## Setup on Windows (same PC as the Fund Flow Scanner)

1. Copy this `trading_team` folder to `G:\My Drive\FundFlowScanner\trading_team`.
2. Double-click `setup_windows.bat`. It installs the packages, creates `secrets.toml`,
   tests Telegram, does a dry run, and schedules the task "Trading Team PM" for
   Tue–Sat at 7:00 AM.
3. Fill in `secrets.toml` (Notepad) when it asks: Telegram bot token and chat id
   (the same bot as the scanner is fine), and `sec_user_agent` as "Your Name your@email".
4. Edit `settings.toml` for your capital, limits and watchlist.

The PC must be on (or asleep with wake timers allowed) at 7:00 AM.

### Or run it in GitHub's cloud (no PC needed)

Put this folder in a GitHub repository, add the secrets `TELEGRAM_BOT_TOKEN`,
`TELEGRAM_CHAT_ID` and `SEC_USER_AGENT`, and the workflow in
`.github/workflows/daily.yml` runs at 7:00 AM SGT. It saves the paper account in `state/`
and the dashboard in `docs/index.html`. To get the dashboard link, turn on GitHub Pages from
`docs/` (a free account needs a public repository for Pages; anyone with the link can see it).

## Everyday commands

```
python run_daily.py                 # the morning run (what the scheduler calls)
python run_daily.py --dry-run       # test: nothing saved, nothing sent
python run_daily.py --no-telegram   # print the message instead of sending it
python run_daily.py --weekly        # force the weekly review and summary
python run_daily.py --test-telegram # check Telegram works
```

**Kill switch:** create an empty file called `KILL_SWITCH` in this folder to stop all
new buys. Delete it to resume. Exits and stops keep being tracked.

## Files the team keeps (`state/`)

`book.json` (paper account), `journal.csv` (all trades with reasons), `strategies.json`
(strategy status and weekly reviews), `last_run.json`, plus caches.

## Limits to know

- With US$2,500 capital, the satellite is US$500. The US$0.99 fee per order means a
  position under about US$200 costs more than 1% in fees. So the Risk Manager allows
  **two satellite stocks at a time** (about US$198 each) until the satellite grows or you raise `capital_usd`.
- Earnings dates and headlines come from free Yahoo feeds and can be late or missing;
  "earnings date unknown" is shown when they are.
- The weekly strategy review uses today's S&P 500 members, so it leans optimistic.
- Not financial advice. Paper-trade first.
