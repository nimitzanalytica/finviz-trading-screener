# Finviz Elite Screener + Auto-Trader

A Python desktop application (Tkinter + Selenium) that scrapes a **Finviz Elite** stock screener, manages a live ticker watchlist, syncs it to **TradingView**, and automatically executes trades on **Alpaca** using the **Ready/Set/Go** candle-close confirmation strategy.

## What It Does

```
Finviz Elite screener (your filters)
        │  Selenium scrapes tickers every 10 seconds
        ▼
  Tkinter GUI — live ticker dashboard
        │  new tickers trigger desktop popup alerts
        ▼
  TradingView watchlist sync (via internal API)
        │  tickers pushed to up to 3 separate watchlists
        ▼
  10:20 AM — Scheduled trade execution (optional)
        │  Body High of Day frozen as trigger price
        ▼
  Ready/Set/Go candle-close watcher (per ticker thread)
        │  waits for 5-min candle to CLOSE ≥ trigger
        ▼
  Alpaca — limit buy + OCO bracket (TP + SL)
```

## Features

**Screener & GUI**
- Auto-login to Finviz Elite on startup via `.env` credentials
- Scrapes tickers every 10 seconds (configurable) using Selenium
- 3-column ticker grid with timestamp of first appearance
- Click ticker to copy to clipboard + toggle reviewed (teal highlight)
- Delete individual tickers or clear all
- Desktop popup + sound alert for new tickers
- Persistent window geometry

**TradingView Sync**
- Syncs full ticker list to a primary watchlist (PUT — replaces)
- Appends new tickers to a 9:30 AM watchlist (POST — additive)
- Appends new tickers to a scheduled scan watchlist (POST — additive)
- Exchange lookup via Alpaca API for proper `NASDAQ:AAPL` formatting

**Scheduled Scan (10:15–11:00 AM ET)**
- Auto-starts at 10:15 AM, auto-stops at 11:00 AM
- At 10:20 AM, freezes the Body High of Day as each ticker's trigger price
- Exports full ticker list + trigger prices to a dated JSON file

**Ready/Set/Go Auto-Trading (optional, off by default)**
- READY = Body High of Day (frozen at 10:20 AM)
- SET = wait for a 5-min candle to CLOSE at or above trigger price
- GO = place limit buy at that candle's close + 2% slippage cap
- Monitors fill → attaches OCO bracket (take profit + stop loss) automatically
- Duplicate prevention — skips tickers with existing positions or pending orders
- Per-ticker watcher threads run until 11:00 AM ET

## Entry Strategy Detail

```
Trigger price:  Body High of Day at 10:20 AM
                (highest of open/close across all 5-min bars since 9:30 AM)

Entry:          Limit buy at candle close + 2% slippage cap
                (fires only when a 5-min candle CLOSES at or above trigger)

Take Profit:    trigger × 1.1342  (+13.42%)
Stop Loss:      trigger × 0.9329  (−6.71%)

Position size:  $5,000 per trade (divided by candle close price)
```

## Setup

### Prerequisites
- Python 3.11+
- Google Chrome (Selenium uses ChromeDriver via webdriver-manager)
- Finviz Elite subscription
- Alpaca account: [alpaca.markets](https://alpaca.markets)
- TradingView account (for watchlist sync)

### Installation

```bash
git clone https://github.com/nimitzanalytica/finviz-trading-screener.git
cd finviz-trading-screener

python -m venv venv
venv\Scripts\activate        # Windows
source venv/bin/activate     # Mac/Linux

pip install -r requirements.txt

cp .env.example .env
# Edit .env with your credentials
```

### Run

```bash
python Finviz_Scraper_Github.py
```

The app auto-logs in to Finviz and begins scraping on startup.

## Environment Variables

```dotenv
# Finviz Elite
FINVIZ_EMAIL=your@email.com
FINVIZ_PASSWORD=your_password
FINVIZ_SCREENER_URL=https://elite.finviz.com/screener.ashx?...

# Alpaca
ALPACA_API_KEY=your_key
ALPACA_SECRET_KEY=your_secret

# TradingView (get session ID from browser cookies)
TV_SESSION_ID=your_32char_session_id
TV_WATCHLIST_ID=your_watchlist_id          # primary (replaced on each sync)
TV_WATCHLIST_ID_930=your_930_watchlist_id  # 9:30 AM mode (appended)
TV_WATCHLIST_ID_SCHED=your_sched_id        # scheduled scan (appended)
```

**How to get TradingView credentials:**
- `TV_SESSION_ID` — browser DevTools → Application → Cookies → `sessionid`
- Watchlist IDs — visible in the TradingView URL when viewing a watchlist

## Configuration

Trading parameters are class-level constants at the top of `FinvizScraperGUI`:

| Parameter | Default | Description |
|---|---|---|
| `INVESTMENT_AMOUNT` | `5000` | Fixed dollar amount per trade |
| `PROFIT_TARGET_PCT` | `13.42` | Take profit % above trigger |
| `STOP_LOSS_PCT` | `6.71` | Stop loss % below trigger |
| `SLIPPAGE_CAP_PCT` | `2.00` | Max fill slippage above candle close |

## GUI Controls

| Button | Action |
|---|---|
| Login & Setup | Manual login (auto-runs on startup if .env is set) |
| Start/Stop Auto-Refresh | Toggle 10-second scraping loop |
| Refresh Now | Single manual scrape |
| Schedule Scan: ON/OFF | Enable 10:15–11:00 AM automated scan |
| 9:30 Watch: ON/OFF | Enable 9:30 AM market-open watchlist mode |
| Enable Auto-Trade | Toggle automated order placement (off by default) |
| Export to JSON | Save current ticker list with timestamps and trigger prices |
| Reset GUI | Clear deleted/reviewed ticker caches |

## Output

On each scheduled scan, a JSON file is saved to the script directory:

```json
{
  "date": "03-18-2026",
  "tickers": {
    "AAPL": { "first_seen": "10:15:32 AM", "trigger_price": 172.45 },
    "TSLA": { "first_seen": "10:16:14 AM", "trigger_price": 248.10 }
  }
}
```

## Requirements

```
selenium
webdriver-manager
alpaca-trade-api
pandas
pytz
python-dotenv
```

## Disclaimer

This software is for educational purposes. Algorithmic trading involves significant financial risk. Always test on paper trading before using real capital.

## License

MIT
