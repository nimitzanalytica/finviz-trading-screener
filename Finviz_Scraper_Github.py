import tkinter as tk
from tkinter import ttk, messagebox
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from webdriver_manager.chrome import ChromeDriverManager
import time
import threading
import json
from datetime import datetime, timedelta
import pytz
import alpaca_trade_api as tradeapi
import pandas as pd
import os
from dotenv import load_dotenv
load_dotenv()
#*!!* change from 5min candles to anything else
#scan time adjust

class FinvizScraperGUI:
    # Trading parameters
    INVESTMENT_AMOUNT = 5000  # $5000 per trade
    PROFIT_TARGET_PCT = 13.42  # +13.42% profit target
    STOP_LOSS_PCT = 6.71     # -6.71% stop loss
    SLIPPAGE_CAP_PCT = 2.00   # 2% max slippage on buy
    
    def __init__(self, root):
        self.root = root
        self.root.title("Finviz Screener Manager + Auto-Trader")
        if not self.load_window_geometry():
            self.root.geometry("500x750")
        self.root.configure(bg='#1e1e1e')
        
        self.FINVIZ_EMAIL = os.getenv("FINVIZ_EMAIL")
        self.FINVIZ_PASSWORD = os.getenv("FINVIZ_PASSWORD")
        self.FINVIZ_SCREENER_URL = os.getenv("FINVIZ_SCREENER_URL")

        self.ALPACA_API_KEY = os.getenv("ALPACA_API_KEY")
        self.ALPACA_SECRET_KEY = os.getenv("ALPACA_SECRET_KEY")
        self.TV_SESSION_ID = os.getenv("TV_SESSION_ID")
        self.TV_WATCHLIST_ID = os.getenv("TV_WATCHLIST_ID")
        self.TV_WATCHLIST_ID_930 = os.getenv("TV_WATCHLIST_ID_930")
        self.TV_WATCHLIST_ID_SCHED = os.getenv("TV_WATCHLIST_ID_SCHED")

        self.ALPACA_BASE_URL = "https://paper-api.alpaca.markets"  # Change to "https://api.alpaca.markets" for live trading
        # ==============================
        
        # Initialize Alpaca
        self.alpaca = None
        self.initialize_alpaca()
        
        self.tickers = []
        self.deleted_tickers = set()
        self.reviewed_tickers = set()
        self.previous_tickers = set()
        # tracks the first time each ticker appeared on the GUI
        self.ticker_timestamps = {}
        self.driver = None
        self.is_running = False
        self.refresh_interval = 10
        self.screener_url = ""
        self.notification_windows = []

        # Schedule scan variables
        self.schedule_enabled = False
        self.scheduled_tickers = {}
        self.schedule_check_id = None
        self.auto_refresh_was_running = False
        self.trades_placed = False
        self.trade_lock = threading.Lock()
        
        self.schedule_930_enabled = False
        self.schedule_930_check_id = None
        self.tickers_930_synced = set()
        self.tickers_sched_synced = set()
        
        # Auto-trade toggle
        self.auto_trade_enabled = tk.BooleanVar(value=False)
        
        # Build GUI
        self.create_widgets()
        
        # AUTO-LOGIN ON STARTUP
        if self.FINVIZ_EMAIL and self.FINVIZ_PASSWORD and self.FINVIZ_SCREENER_URL:
            self.root.after(500, self.auto_login)
            
    def sync_to_tradingview(self, tickers):
        """Sync tickers to TradingView watchlist using Alpaca for exchange lookup"""
        if not self.TV_SESSION_ID or not self.TV_WATCHLIST_ID:
            print("⚠️  TradingView credentials not set in .env, skipping sync")
            return

        try:
            import requests

            print(f"\n📺 Syncing {len(tickers)} tickers to TradingView...")

            symbols = []
            for ticker in tickers:
                try:
                    asset = self.alpaca.get_asset(ticker)
                    exchange = asset.exchange
                    symbols.append(f"{exchange}:{ticker}")
                except Exception as e:
                    print(f"  ⚠️  Could not get exchange for {ticker}, defaulting to NASDAQ")
                    symbols.append(f"NASDAQ:{ticker}")

            headers = {
                "Cookie": f"sessionid={self.TV_SESSION_ID}",
                "Content-Type": "application/json"
            }

            response = requests.put(
                f"https://www.tradingview.com/api/v1/symbols_list/custom/{self.TV_WATCHLIST_ID}/",
                headers=headers,
                json={"symbols": symbols}
            )

            if response.status_code == 200:
                print(f"  ✓ TradingView watchlist updated with {len(symbols)} tickers!")
            else:
                print(f"  ✗ TradingView sync failed: {response.status_code} - {response.text}")

        except Exception as e:
            print(f"  ✗ TradingView sync error: {e}")
            
    def add_tickers_to_930_watchlist(self, new_tickers):
        if not self.TV_SESSION_ID or not self.TV_WATCHLIST_ID_930:
            print("⚠️  TV_WATCHLIST_ID_930 not set in .env, skipping 9:30 watchlist sync")
            return

        if not new_tickers:
            return

        try:
            import requests

            headers = {
                "Cookie": f"sessionid={self.TV_SESSION_ID}",
                "Content-Type": "application/json",
                "Origin": "https://www.tradingview.com",
                "Referer": "https://www.tradingview.com/",
                "x-requested-with": "XMLHttpRequest",
                "x-language": "en",
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/145.0.0.0 Safari/537.36"
            }

            symbols_to_add = []
            for ticker in new_tickers:
                if ticker in self.tickers_930_synced:
                    continue
                try:
                    asset = self.alpaca.get_asset(ticker)
                    exchange = asset.exchange
                    symbols_to_add.append(f"{exchange}:{ticker}")
                    print(f"  🔍 {ticker} → {exchange}:{ticker}")
                except Exception:
                    print(f"  ⚠️  Could not get exchange for {ticker}, defaulting to NASDAQ")
                    symbols_to_add.append(f"NASDAQ:{ticker}")

            if not symbols_to_add:
                print(f"  ℹ️  No new tickers to append to 9:30 watchlist")
                return

            response = requests.post(
                f"https://www.tradingview.com/api/v1/symbols_list/custom/{self.TV_WATCHLIST_ID_930}/append/",
                headers=headers,
                json=symbols_to_add
            )

            print(f"  🔍 POST /append/ status: {response.status_code}")
            print(f"  🔍 POST /append/ response: {response.text[:300]}")

            if response.status_code == 200:
                print(f"  ✓ 9:30 watchlist: appended {len(symbols_to_add)} tickers → {[s.split(':')[-1] for s in symbols_to_add]}")
                self.tickers_930_synced.update(new_tickers)
            else:
                print(f"  ✗ 9:30 watchlist append failed: {response.status_code} - {response.text}")

        except Exception as e:
            import traceback
            print(f"  ✗ 9:30 watchlist sync error: {e}")
            traceback.print_exc()
            
    def add_tickers_to_sched_watchlist(self, new_tickers):
        if not self.TV_SESSION_ID or not self.TV_WATCHLIST_ID_SCHED:
            print("⚠️  TV_WATCHLIST_ID_SCHED not set in .env, skipping schedule watchlist sync")
            return

        if not new_tickers:
            return

        try:
            import requests

            headers = {
                "Cookie": f"sessionid={self.TV_SESSION_ID}",
                "Content-Type": "application/json",
                "Origin": "https://www.tradingview.com",
                "Referer": "https://www.tradingview.com/",
                "x-requested-with": "XMLHttpRequest",
                "x-language": "en",
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/145.0.0.0 Safari/537.36"
            }

            symbols_to_add = []
            for ticker in new_tickers:
                if ticker in self.tickers_sched_synced:
                    continue
                try:
                    asset = self.alpaca.get_asset(ticker)
                    exchange = asset.exchange
                    symbols_to_add.append(f"{exchange}:{ticker}")
                    print(f"  🔍 {ticker} → {exchange}:{ticker}")
                except Exception:
                    print(f"  ⚠️  Could not get exchange for {ticker}, defaulting to NASDAQ")
                    symbols_to_add.append(f"NASDAQ:{ticker}")

            if not symbols_to_add:
                print("  ℹ️  No new tickers to append to schedule watchlist")
                return

            response = requests.post(
                f"https://www.tradingview.com/api/v1/symbols_list/custom/{self.TV_WATCHLIST_ID_SCHED}/append/",
                headers=headers,
                json=symbols_to_add
            )

            if response.status_code == 200:
                print(f"  ✓ Schedule watchlist: appended {len(symbols_to_add)} tickers → {[s.split(':')[-1] for s in symbols_to_add]}")
                self.tickers_sched_synced.update(new_tickers)
            else:
                print(f"  ✗ Schedule watchlist append failed: {response.status_code} - {response.text}")

        except Exception as e:
            import traceback
            print(f"  ✗ Schedule watchlist sync error: {e}")
            traceback.print_exc()
            
    def toggle_930_scan(self):
        """Toggle the 9:30 AM auto-start + watchlist sync on/off"""
        self.schedule_930_enabled = not self.schedule_930_enabled

        if self.schedule_930_enabled:
            self.schedule_930_btn.config(text="9:30 Watch: ON", bg='#E91E63')
            self.tickers_930_synced.clear()
            self.check_930_schedule_time()
            print("✓ 9:30 AM watchlist mode enabled — will auto-start at market open")
        else:
            self.schedule_930_btn.config(text="9:30 Watch: OFF", bg='#9E9E9E')
            if self.schedule_930_check_id:
                self.root.after_cancel(self.schedule_930_check_id)
                self.schedule_930_check_id = None
            print("9:30 AM watchlist mode disabled")

    def check_930_schedule_time(self):
        """Start auto-refresh at exactly 9:30 AM ET if not already running.
        Auto-disables at 4:00 PM ET (market close)."""
        if not self.schedule_930_enabled:
            return

        eastern = pytz.timezone("America/New_York")
        now = datetime.now(eastern)
        current_time = now.hour * 60 + now.minute

        market_open  = 9 * 60 + 30   # 9:30 AM
        market_close = 16 * 60        # 4:00 PM

        if current_time >= market_close:
            print("🔔 4:00 PM ET reached — auto-disabling 9:30 Watch mode")
            self.schedule_930_enabled = False
            self.schedule_930_btn.config(text="9:30 Watch: OFF", bg='#9E9E9E')
            if self.schedule_930_check_id:
                self.root.after_cancel(self.schedule_930_check_id)
                self.schedule_930_check_id = None
            return

        if current_time >= market_open and not self.is_running and self.driver:
            print("⏰ 9:30 AM reached — starting auto-refresh for watchlist monitoring")
            self.refresh_interval = int(self.interval_var.get())
            self.is_running = True
            self.toggle_btn.config(text="Stop Auto-Refresh", bg='#f44336')
            self.update_status("9:30 scan active", "#E91E63")
            self.auto_refresh_loop()

        self.schedule_930_check_id = self.root.after(30000, self.check_930_schedule_time)
    
    def initialize_alpaca(self):
        """Initialize Alpaca API connection"""
        try:
            self.alpaca = tradeapi.REST(
                self.ALPACA_API_KEY,
                self.ALPACA_SECRET_KEY,
                self.ALPACA_BASE_URL,
                api_version='v2'
            )
            account = self.alpaca.get_account()
            print(f"✓ Alpaca connected - Status: {account.status}")
            print(f"  Buying Power: ${float(account.buying_power):,.2f}")
            print(f"  Portfolio Value: ${float(account.portfolio_value):,.2f}")
        except Exception as e:
            print(f"✗ Failed to initialize Alpaca: {e}")
            self.alpaca = None
            messagebox.showerror("Alpaca Error", 
                               f"Failed to connect to Alpaca API:\n{str(e)}\n\nTrading will be disabled.")
    
    def has_existing_position_or_order(self, ticker):
        """
        Check if we already have an open position or pending order for this ticker.
        Returns: (has_position, details_message)
        """
        if not self.alpaca:
            return False, ""
        
        try:
            try:
                position = self.alpaca.get_position(ticker)
                entry_price = float(position.avg_entry_price)
                qty = float(position.qty)
                current_price = float(position.current_price)
                unrealized_pl = float(position.unrealized_pl)
                unrealized_plpc = float(position.unrealized_plpc) * 100
                
                details = (
                    f"Existing position in {ticker}:\n"
                    f"  Entry: ${entry_price:.2f}\n"
                    f"  Quantity: {qty:.0f} shares\n"
                    f"  Current: ${current_price:.2f}\n"
                    f"  P/L: ${unrealized_pl:+,.2f} ({unrealized_plpc:+.2f}%)"
                )
                return True, details
            except:
                pass
            
            orders = self.alpaca.list_orders(status='open', symbols=[ticker])
            if orders:
                order = orders[0]
                order_type = order.type.upper()
                side = order.side.upper()
                qty = float(order.qty)
                
                details = (
                    f"Pending {side} order for {ticker}:\n"
                    f"  Type: {order_type}\n"
                    f"  Quantity: {qty:.0f} shares\n"
                    f"  Status: {order.status}"
                )
                return True, details
            
            return False, ""
            
        except Exception as e:
            print(f"Error checking position/order for {ticker}: {e}")
            return False, ""
        
    def round_price_for_alpaca(self, price):
        """
        Round price according to Alpaca's pricing rules:
        - Stocks >= $1.00: Round to 2 decimal places
        - Stocks < $1.00: Round to 4 decimal places
        """
        if price >= 1.00:
            return round(price, 2)
        else:
            return round(price, 4)
    
    def get_body_high_of_day(self, ticker, end_dt=None):
        """
        Get the body high of the day (higher of open/close from 5-min bars)
        Starting from market open (9:30 AM ET), not including pre-market.
        Optional end_dt caps the bar range (used to freeze trigger price at 10:20).
        """
        try:
            eastern = pytz.timezone("America/New_York")
            now = datetime.now(eastern)

            market_open = now.replace(hour=9, minute=30, second=0, microsecond=0)
            end = end_dt if end_dt else now

            bars = self.alpaca.get_bars(
                ticker,
                '5Min',
                start=market_open.isoformat(),
                end=end.isoformat(),
                limit=1000
            ).df

            if bars.empty:
                print(f"✗ No bar data for {ticker}")
                return None

            bars['body_high'] = bars[['open', 'close']].max(axis=1)
            body_high = self.round_price_for_alpaca(float(bars['body_high'].max()))
            current_price = float(bars['close'].iloc[-1])

            print(f"{ticker}: Body High = ${body_high:.2f}, Current = ${current_price:.2f}")
            return body_high

        except Exception as e:
            print(f"✗ Error getting body high for {ticker}: {e}")
            return None
    
    def is_market_hours(self):
        """Check if current time is during market hours (9:30am-4:00pm ET)"""
        eastern = pytz.timezone("America/New_York")
        now = datetime.now(eastern)
        
        if now.weekday() >= 5:
            return False
        
        market_open = now.replace(hour=9, minute=30, second=0, microsecond=0)
        market_close = now.replace(hour=16, minute=0, second=0, microsecond=0)
        
        return market_open <= now <= market_close
    
    def place_stop_limit_buy_with_exits(self, ticker, trigger_price):
        """
        Place Stop-Limit Buy order with OCO profit target and stop loss.
        """
        try:
            if not self.alpaca:
                print("✗ Alpaca API not initialized")
                return False
            
            has_position, details = self.has_existing_position_or_order(ticker)
            if has_position:
                print(f"⚠️  {ticker}: SKIPPING - Already invested or have pending order")
                print(f"     {details.replace(chr(10), chr(10) + '     ')}")
                return False
            
            trigger_price = self.round_price_for_alpaca(trigger_price)
            qty = int(self.INVESTMENT_AMOUNT / trigger_price)
            
            if qty <= 0:
                print(f"✗ {ticker}: Quantity too small (investment ${self.INVESTMENT_AMOUNT} / price ${trigger_price:.2f})")
                return False
            
            limit_price = self.round_price_for_alpaca(trigger_price * (1 + self.SLIPPAGE_CAP_PCT/100))
            profit_target_price = self.round_price_for_alpaca(trigger_price * (1 + self.PROFIT_TARGET_PCT/100))
            stop_loss_price = self.round_price_for_alpaca(trigger_price * (1 - self.STOP_LOSS_PCT/100))
            
            buy_order = self.alpaca.submit_order(
                symbol=ticker,
                qty=qty,
                side='buy',
                type='stop_limit',
                time_in_force='gtc',
                stop_price=trigger_price,
                limit_price=limit_price
            )
            
            print(f"✓ {ticker}: Stop-Limit BUY order placed")
            print(f"  - Trigger: ${trigger_price:.2f}")
            print(f"  - Max Fill Price: ${limit_price:.2f} (+{self.SLIPPAGE_CAP_PCT}% slippage cap)")
            print(f"  - Quantity: {qty} shares")
            print(f"  - Target Cost: ${qty * trigger_price:,.2f}")
            
            def monitor_and_add_exits():
                try:
                    while True:
                        time.sleep(5)
                        try:
                            order_status = self.alpaca.get_order(buy_order.id)
                            
                            if order_status.status == 'filled':
                                actual_fill_price = float(order_status.filled_avg_price)
                                print(f"✓ {ticker}: Buy order FILLED at ${actual_fill_price:.2f}")
                                print(f"  Waiting 3 seconds for position to settle...")
                                time.sleep(3)
                                print(f"  Placing OCO exit orders with Alpaca...")
                                
                                max_retries = 5
                                retry_count = 0
                                orders_placed = False
                                wait_times = [5, 10, 15, 30]
                                
                                while retry_count < max_retries and not orders_placed:
                                    try:
                                        oco_order = self.alpaca.submit_order(
                                            symbol=ticker,
                                            qty=qty,
                                            side='sell',
                                            type='limit',
                                            time_in_force='gtc',
                                            order_class='oco',
                                            take_profit={'limit_price': profit_target_price},
                                            stop_loss={'stop_price': stop_loss_price}
                                        )
                                        print(f"  ✓✓ {ticker}: OCO ORDERS PLACED! ✓✓")
                                        print(f"  ✓ Profit Target: ${profit_target_price:.2f} (+{self.PROFIT_TARGET_PCT}%)")
                                        print(f"  ✓ Stop Loss: ${stop_loss_price:.2f} (-{self.STOP_LOSS_PCT}%) MARKET")
                                        orders_placed = True
                                        
                                    except Exception as e:
                                        error_msg = str(e)
                                        if "insufficient qty" in error_msg.lower() and retry_count < max_retries - 1:
                                            retry_count += 1
                                            wait_time = wait_times[retry_count - 1]
                                            print(f"  ⚠️ Position not ready, retrying in {wait_time}s... ({retry_count}/{max_retries})")
                                            time.sleep(wait_time)
                                        else:
                                            print(f"  ✗✗ ERROR placing OCO: {e}")
                                            print(f"  ⚠️ MANUALLY ADD TP/SL FOR {ticker} IMMEDIATELY!")
                                            break
                                break
                                
                            elif order_status.status in ['canceled', 'expired', 'rejected']:
                                print(f"✗ {ticker}: Buy order {order_status.status}")
                                break
                                
                        except Exception as e:
                            print(f"✗ Error checking order status: {e}")
                            break
                            
                except Exception as e:
                    print(f"✗ Error in monitor thread: {e}")
            
            thread = threading.Thread(target=monitor_and_add_exits, daemon=True)
            thread.start()
            return True
            
        except Exception as e:
            print(f"✗ Error placing order for {ticker}: {e}")
            return False

    def watch_for_candle_close_entry(self, ticker, trigger_price):
        """
        Ready = trigger_price (body high of day at 10:20 AM)
        Set   = wait for a 5-min candle to CLOSE at or above trigger_price
        Go    = place a limit buy at that candle's close price (+ 2% slippage cap)

        Polls every 30 seconds. Gives up at 11:00 AM ET.
        Uses a 35-second buffer to ensure Alpaca has published the completed bar.
        """
        eastern = pytz.timezone("America/New_York")
        print(f"\n👀 {ticker}: Watching for 5-min candle close ≥ ${trigger_price:.2f} (Ready...)")

        last_checked_bar = None

        while True:
            try:
                now = datetime.now(eastern)
                current_time = now.hour * 60 + now.minute

                # Stop watching at 11:00 AM
                if current_time >= 11 * 60:
                    print(f"⏰ {ticker}: 11:00 AM reached — cancelling candle watch")
                    break

                # ── Identify the last COMPLETED 5-min candle ──
                # Add a 35-second buffer to ensure Alpaca has published the bar
                buffered_now = now - timedelta(seconds=35)
                buffered_now = buffered_now.replace(second=0, microsecond=0)

                # Snap to the most recent completed 5-min boundary
                minutes_into_bar = buffered_now.minute % 5
                candle_close = buffered_now - timedelta(minutes=minutes_into_bar)
                candle_open  = candle_close - timedelta(minutes=5)

                # Skip if we already evaluated this candle
                if candle_close == last_checked_bar:
                    time.sleep(15)
                    continue

                bars = self.alpaca.get_bars(
                    ticker,
                    '5Min',
                    start=candle_open.isoformat(),
                    end=candle_close.isoformat(),
                    limit=1
                ).df

                if bars.empty:
                    print(f"  {ticker}: No bar data yet for "
                          f"{candle_open.strftime('%H:%M')}–{candle_close.strftime('%H:%M')}, retrying...")
                    time.sleep(15)
                    continue

                last_bar_close = self.round_price_for_alpaca(float(bars['close'].iloc[-1]))
                last_checked_bar = candle_close  # stamp AFTER successful fetch

                print(f"  {ticker}: Candle {candle_open.strftime('%H:%M')}–"
                      f"{candle_close.strftime('%H:%M')} closed at ${last_bar_close:.2f} "
                      f"(need ≥ ${trigger_price:.2f}) — Set...")

                if last_bar_close >= trigger_price:
                    # GO — place limit buy at candle close price
                    print(f"  ✅ {ticker}: Candle closed at ${last_bar_close:.2f} ≥ "
                          f"${trigger_price:.2f} — GO! Placing limit buy...")

                    limit_price = self.round_price_for_alpaca(
                        last_bar_close * (1 + self.SLIPPAGE_CAP_PCT / 100)
                    )
                    qty = int(self.INVESTMENT_AMOUNT / last_bar_close)

                    if qty <= 0:
                        print(f"✗ {ticker}: Quantity too small, skipping")
                        break

                    profit_target_price = self.round_price_for_alpaca(
                        last_bar_close * (1 + self.PROFIT_TARGET_PCT / 100)
                    )
                    stop_loss_price = self.round_price_for_alpaca(
                        last_bar_close * (1 - self.STOP_LOSS_PCT / 100)
                    )

                    # Check for existing position/order before placing
                    has_position, details = self.has_existing_position_or_order(ticker)
                    if has_position:
                        print(f"⚠️  {ticker}: Already invested, skipping")
                        break

                    # Place straight limit buy (candle already confirmed — not a stop-limit)
                    buy_order = self.alpaca.submit_order(
                        symbol=ticker,
                        qty=qty,
                        side='buy',
                        type='limit',
                        time_in_force='day',
                        limit_price=limit_price
                    )

                    print(f"✓ {ticker}: Limit BUY placed at ${limit_price:.2f} "
                          f"(candle close ${last_bar_close:.2f} + {self.SLIPPAGE_CAP_PCT}% slippage)")
                    print(f"  Qty: {qty} | TP: ${profit_target_price:.2f} | "
                          f"SL: ${stop_loss_price:.2f}")

                    # Monitor for fill and attach OCO exits
                    def monitor_and_add_exits():
                        try:
                            while True:
                                time.sleep(5)
                                order_status = self.alpaca.get_order(buy_order.id)

                                if order_status.status == 'filled':
                                    actual_fill = float(order_status.filled_avg_price)
                                    print(f"✓ {ticker}: Filled at ${actual_fill:.2f}, placing OCO...")
                                    time.sleep(3)

                                    max_retries = 5
                                    retry_count = 0
                                    wait_times = [5, 10, 15, 30]

                                    while retry_count < max_retries:
                                        try:
                                            self.alpaca.submit_order(
                                                symbol=ticker,
                                                qty=qty,
                                                side='sell',
                                                type='limit',
                                                time_in_force='gtc',
                                                order_class='oco',
                                                take_profit={'limit_price': profit_target_price},
                                                stop_loss={'stop_price': stop_loss_price}
                                            )
                                            print(f"  ✓✓ {ticker}: OCO placed — "
                                                  f"TP ${profit_target_price:.2f} / "
                                                  f"SL ${stop_loss_price:.2f}")
                                            break
                                        except Exception as e:
                                            if "insufficient qty" in str(e).lower() and retry_count < max_retries - 1:
                                                retry_count += 1
                                                time.sleep(wait_times[retry_count - 1])
                                            else:
                                                print(f"  ✗✗ {ticker}: OCO failed — {e}")
                                                print(f"  ⚠️ MANUALLY ADD TP/SL FOR {ticker}!")
                                                break
                                    break

                                elif order_status.status in ['canceled', 'expired', 'rejected']:
                                    print(f"✗ {ticker}: Buy order {order_status.status}")
                                    break

                        except Exception as e:
                            print(f"✗ {ticker}: Monitor error — {e}")

                    threading.Thread(target=monitor_and_add_exits, daemon=True).start()
                    break  # Done watching this ticker

                time.sleep(30)

            except Exception as e:
                print(f"✗ {ticker}: Candle watch error — {e}")
                time.sleep(30)

    def execute_scheduled_trades(self, tickers_to_trade=None):
        """
        Execute trades for tickers remaining on GUI after 10:20 AM.
        Launches a candle-close watcher thread per ticker (Ready/Set/Go logic).
        The trade_lock ensures trades_placed is checked and set atomically.
        """
        with self.trade_lock:
            if self.trades_placed:
                print("ℹ️  Trades already placed today, skipping")
                return

            if not self.auto_trade_enabled.get():
                print("⚠️  Auto-trading is disabled, skipping trade execution")
                return
            
            if not self.alpaca:
                print("✗ Alpaca API not available, cannot execute trades")
                return
            
            if tickers_to_trade is None:
                tickers_to_trade = list(self.tickers)

            if not tickers_to_trade:
                print("ℹ️  No tickers in snapshot to trade")
                return

            if not self.is_market_hours():
                print("✗ Market is closed, cannot place trades")
                self.root.after(0, lambda: messagebox.showerror("Market Closed", 
                                   "Market is currently closed.\nTrades can only be placed during market hours (9:30 AM - 4:00 PM ET)."))
                return

            print(f"\n{'='*60}")
            print(f"🔥 EXECUTING TRADES — CANDLE CLOSE CONFIRMATION MODE")
            print(f"📊 {len(tickers_to_trade)} tickers to evaluate (remaining on GUI)")
            print(f"📁 JSON saved {len(self.scheduled_tickers)} tickers (full scan history)")
            print(f"🗑️  {len(self.scheduled_tickers) - len(tickers_to_trade)} tickers were deleted during scan")
            print(f"")
            print(f"ENTRY METHOD:")
            print(f"  • READY  = Body High of Day (trigger price)")
            print(f"  • SET    = Wait for 5-min candle to CLOSE ≥ trigger price")
            print(f"  • GO     = Limit buy at that candle's close + {self.SLIPPAGE_CAP_PCT}% slippage")
            print(f"{'='*60}\n")
            
            watchers_started = 0
            skipped_duplicates = 0
            failed = 0

            # Capture 10:20 AM as the end_dt so body high is frozen at this moment
            eastern = pytz.timezone("America/New_York")
            trade_trigger_dt = datetime.now(eastern)

            for ticker in tickers_to_trade:
                print(f"\n--- Processing {ticker} ---")
                
                has_position, details = self.has_existing_position_or_order(ticker)
                if has_position:
                    print(f"⚠️  {ticker}: SKIPPING - Already invested or have pending order")
                    print(f"     {details.replace(chr(10), chr(10) + '     ')}")

                    first_seen = self.scheduled_tickers.get(ticker, {}).get('first_seen', 'Unknown')
                    self.scheduled_tickers[ticker] = {
                        'first_seen': first_seen,
                        'skipped': 'Already invested',
                        'details': details.replace('\n', ' | ')
                    }
                    skipped_duplicates += 1
                    continue
                
                print(f"📊 Getting Body High of Day for {ticker} (frozen at 10:20 AM)...")
                # Pass end_dt to freeze the body high at exactly 10:20 AM
                body_high = self.get_body_high_of_day(ticker, end_dt=trade_trigger_dt)
                
                if body_high is None:
                    print(f"✗ Could not get body high for {ticker}, skipping")
                    first_seen = self.scheduled_tickers.get(ticker, {}).get('first_seen', 'Unknown')
                    self.scheduled_tickers[ticker] = {
                        'first_seen': first_seen,
                        'trigger_price': None,
                        'error': 'Could not get body high'
                    }
                    failed += 1
                    continue
                
                # Save trigger price to JSON
                first_seen = self.scheduled_tickers.get(ticker, {}).get('first_seen', 'Unknown')
                self.scheduled_tickers[ticker] = {
                    'first_seen': first_seen,
                    'trigger_price': body_high
                }

                # Launch candle-close watcher — Ready/Set/Go
                threading.Thread(
                    target=self.watch_for_candle_close_entry,
                    args=(ticker, body_high),
                    daemon=True
                ).start()
                watchers_started += 1

                time.sleep(0.5)
            
            print(f"\n{'='*60}")
            print(f"WATCHER THREADS LAUNCHED")
            print(f"👀 Watching: {watchers_started} tickers")
            print(f"⚠️  Skipped (Duplicates): {skipped_duplicates}")
            print(f"✗ Failed: {failed}")
            print(f"Each ticker will enter when its 5-min candle closes ≥ trigger price")
            print(f"{'='*60}\n")
            
            # Mark trades as placed
            self.trades_placed = True

            # Save JSON
            self.save_scheduled_tickers()

            self.root.after(0, lambda: messagebox.showinfo(
                "Watchers Active",
                f"👀 Watching {watchers_started} tickers for candle-close confirmation\n"
                f"⚠️  Skipped {skipped_duplicates} duplicates\n"
                f"✗ Failed {failed}\n\n"
                f"Entry fires when a 5-min candle closes ≥ trigger price.\n"
                f"Watching until 11:00 AM ET.\n\n"
                "Check console for live updates."
            ))

    def execute_single_trade(self, ticker):
        """
        Evaluate and launch a candle-close watcher for a single ticker.
        Called for tickers that appear on the GUI after 10:20 AM during the scan window.
        """
        if not self.auto_trade_enabled.get():
            return
        if not self.alpaca:
            return
        if not self.is_market_hours():
            return

        print(f"\n--- [Post-10:20 Trade] Processing {ticker} ---")

        has_position, details = self.has_existing_position_or_order(ticker)
        if has_position:
            print(f"⚠️  {ticker}: SKIPPING - Already invested or have pending order")
            print(f"     {details.replace(chr(10), chr(10) + '     ')}")
            return

        body_high = self.get_body_high_of_day(ticker)
        if body_high is None:
            print(f"✗ Could not get body high for {ticker}, skipping")
            return

        # Save to scheduled_tickers for JSON
        first_seen = self.scheduled_tickers.get(ticker, {}).get('first_seen', 'Unknown')
        self.scheduled_tickers[ticker] = {
            'first_seen': first_seen,
            'trigger_price': body_high
        }

        # Launch candle-close watcher — Ready/Set/Go
        threading.Thread(
            target=self.watch_for_candle_close_entry,
            args=(ticker, body_high),
            daemon=True
        ).start()

    def show_new_ticker_notification(self, new_tickers):
        """Show a popup notification for new tickers"""
        if not new_tickers:
            return
        
        for window in self.notification_windows[:]:
            try:
                window.destroy()
                self.notification_windows.remove(window)
            except:
                pass
        
        notification = tk.Toplevel(self.root)
        notification.title("New Ticker Alert!")
        notification.attributes('-topmost', True)
        notification.overrideredirect(True)
        notification.configure(bg='#4CAF50')
        
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        
        notif_width = 300
        notif_height = 140 + (len(new_tickers) * 40)
        
        x_pos = screen_width - notif_width - 20
        y_pos = 50
        
        notification.geometry(f"{notif_width}x{notif_height}+{x_pos}+{y_pos}")
        
        border_frame = tk.Frame(notification, bg='#2d7a3d', bd=0)
        border_frame.pack(fill=tk.BOTH, expand=True, padx=2, pady=2)
        
        content_frame = tk.Frame(border_frame, bg='#4CAF50')
        content_frame.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        title_label = tk.Label(content_frame, text="🔔 NEW TICKER ALERT!", 
                              font=('Arial', 14, 'bold'), 
                              bg='#4CAF50', fg='white')
        title_label.pack(pady=(5, 10))
        
        for ticker in new_tickers:
            ticker_frame = tk.Frame(content_frame, bg='#ffffff', bd=1, relief=tk.RAISED)
            ticker_frame.pack(fill=tk.X, padx=10, pady=3)
            
            ticker_label = tk.Label(ticker_frame, text=ticker, 
                                   font=('Arial', 16, 'bold'), 
                                   bg='#ffffff', fg='#2d7a3d',
                                   pady=5)
            ticker_label.pack()
        
        close_btn = tk.Button(content_frame, text="✕ Close", 
                             command=notification.destroy,
                             bg='#2d7a3d', fg='white', 
                             font=('Arial', 10, 'bold'),
                             relief=tk.FLAT, cursor='hand2')
        close_btn.pack(pady=(10, 5))
        
        self.notification_windows.append(notification)
        
        def auto_close():
            try:
                if notification in self.notification_windows:
                    notification.destroy()
                    self.notification_windows.remove(notification)
            except:
                pass
        
        notification.after(10000, auto_close)
        
        try:
            try:
                import winsound
                winsound.MessageBeep(winsound.MB_ICONASTERISK)
            except ImportError:
                notification.bell()
                notification.after(200, notification.bell)
                notification.after(400, notification.bell)
        except:
            pass
    
    def auto_login(self):
        """Auto-login on startup using hardcoded credentials"""
        self.screener_url = self.FINVIZ_SCREENER_URL
        self.initialize_driver(self.FINVIZ_EMAIL, self.FINVIZ_PASSWORD)
    
    def setup_scraper(self):
        """Setup login and screener URL"""
        if self.FINVIZ_EMAIL and self.FINVIZ_PASSWORD and self.FINVIZ_SCREENER_URL:
            self.screener_url = self.FINVIZ_SCREENER_URL
            self.initialize_driver(self.FINVIZ_EMAIL, self.FINVIZ_PASSWORD)
            return
        
        dialog = tk.Toplevel(self.root)
        dialog.title("Finviz Login")
        dialog.geometry("400x250")
        dialog.configure(bg='#2d2d2d')
        dialog.grab_set()
        
        tk.Label(dialog, text="Email:", bg='#2d2d2d', fg='white').pack(pady=5)
        email_entry = tk.Entry(dialog, width=40)
        email_entry.pack()
        
        tk.Label(dialog, text="Password:", bg='#2d2d2d', fg='white').pack(pady=5)
        password_entry = tk.Entry(dialog, width=40, show='*')
        password_entry.pack()
        
        tk.Label(dialog, text="Screener URL:", bg='#2d2d2d', fg='white').pack(pady=5)
        url_entry = tk.Entry(dialog, width=40)
        url_entry.insert(0, self.screener_url if self.screener_url else "https://elite.finviz.com/screener.ashx?...")
        url_entry.pack()
        
        def start_setup():
            email = email_entry.get()
            password = password_entry.get()
            screener_url = url_entry.get()
            
            if not all([email, password, screener_url]):
                messagebox.showerror("Error", "All fields required!")
                return
            
            self.screener_url = screener_url
            dialog.destroy()
            self.initialize_driver(email, password)
        
        tk.Button(dialog, text="Connect", command=start_setup,
                 bg='#4CAF50', fg='white', font=('Arial', 11, 'bold')).pack(pady=15)
    
    def initialize_driver(self, email, password):
        """Initialize Selenium driver and login"""
        try:
            self.update_status("Connecting...", "orange")
            
            if self.driver:
                self.driver.quit()
            
            chrome_options = Options()
            chrome_options.add_argument('--disable-blink-features=AutomationControlled')
            chrome_options.add_experimental_option("excludeSwitches", ["enable-automation"])
            chrome_options.add_experimental_option('useAutomationExtension', False)
            
            self.driver = webdriver.Chrome(
                service=Service(ChromeDriverManager().install()),
                options=chrome_options
            )
            
            self.driver.get("https://elite.finviz.com/login-email?remember=true")
            time.sleep(3)
            
            wait = WebDriverWait(self.driver, 10)
            
            try:
                email_field = wait.until(EC.presence_of_element_located((By.NAME, "email")))
            except:
                email_field = wait.until(EC.presence_of_element_located((By.ID, "email")))
            
            try:
                password_field = self.driver.find_element(By.NAME, "password")
            except:
                password_field = self.driver.find_element(By.ID, "password")
            
            email_field.clear()
            email_field.send_keys(email)
            time.sleep(0.5)
            
            password_field.clear()
            password_field.send_keys(password)
            time.sleep(0.5)
            
            try:
                login_button = self.driver.find_element(By.CSS_SELECTOR, "button[type='submit']")
            except:
                try:
                    login_button = self.driver.find_element(By.CSS_SELECTOR, "input[type='submit']")
                except:
                    try:
                        login_button = self.driver.find_element(By.XPATH, "//button[contains(text(), 'Log')]")
                    except:
                        login_button = self.driver.find_element(By.TAG_NAME, "button")
            
            login_button.click()
            time.sleep(4)
            
            self.driver.get(self.screener_url)
            time.sleep(3)
            
            self.update_status("Connected", "green")
            self.toggle_btn.config(state=tk.NORMAL)
            self.manual_btn.config(state=tk.NORMAL)
            
            self.scrape_current_page()
            
            messagebox.showinfo("Success", "Connected to Finviz!\nReady to auto-refresh.")
            
        except Exception as e:
            self.update_status("Connection failed", "red")
            messagebox.showerror("Error", f"Login failed:\n{str(e)}")
            if self.driver:
                self.driver.quit()
                self.driver = None
    
    def scrape_current_page(self):
        """Scrape tickers from current page"""
        if not self.driver:
            return
        
        try:
            self.driver.refresh()
            time.sleep(2)
            
            ticker_elements = []
            
            try:
                ticker_elements = self.driver.find_elements(By.CSS_SELECTOR, "a.screener-link-primary")
                print(f"Selector 1 found {len(ticker_elements)} elements")
            except:
                pass
            
            if not ticker_elements:
                try:
                    ticker_elements = self.driver.find_elements(By.CSS_SELECTOR, "a.tab-link")
                    print(f"Selector 2 found {len(ticker_elements)} elements")
                except:
                    pass
            
            if not ticker_elements:
                try:
                    ticker_elements = self.driver.find_elements(By.XPATH, "//td[@class='screener-body-table-nw']/a")
                    print(f"Selector 3 found {len(ticker_elements)} elements")
                except:
                    pass
            
            if not ticker_elements:
                try:
                    ticker_elements = self.driver.find_elements(By.XPATH, "//table[@id='screener-table']//td[1]/a")
                    print(f"Selector 4 found {len(ticker_elements)} elements")
                except:
                    pass
            
            if not ticker_elements:
                try:
                    ticker_elements = self.driver.find_elements(By.XPATH, "//div[@id='screener-content']//a[contains(@href, 'quote.ashx')]")
                    print(f"Selector 5 found {len(ticker_elements)} elements")
                except:
                    pass
            
            invalid_tickers = {"10s", "1min", "off"}

            scraped_tickers = []
            for element in ticker_elements:
                ticker = element.text.strip()
                if ticker and len(ticker) <= 5 and ticker.lower() not in invalid_tickers:
                    scraped_tickers.append(ticker)
                    print(f"Found ticker: {ticker}")
            
            print(f"Total scraped: {len(scraped_tickers)} tickers")
            
            if self.schedule_enabled and scraped_tickers:
                for ticker in scraped_tickers:
                    if ticker not in self.scheduled_tickers:
                        self.scheduled_tickers[ticker] = {
                            'first_seen': datetime.now().strftime("%I:%M:%S %p")
                        }
            
            filtered_tickers = [t for t in scraped_tickers if t not in self.deleted_tickers]
            
            print(f"After filtering deleted: {len(filtered_tickers)} tickers")
            
            current_ticker_set = set(filtered_tickers)
            
            if self.previous_tickers:
                new_tickers = current_ticker_set - self.previous_tickers
            else:
                new_tickers = current_ticker_set

            if new_tickers:
                print(f"NEW TICKERS DETECTED: {new_tickers}")
                if self.previous_tickers:
                    self.show_new_ticker_notification(list(new_tickers))

                # Push to 9:30 watchlist
                if self.schedule_930_enabled:
                    unseen = [t for t in new_tickers if t not in self.tickers_930_synced]
                    print(f"🔍 DEBUG scrape: schedule_930_enabled={self.schedule_930_enabled}")
                    print(f"🔍 DEBUG scrape: new_tickers={new_tickers}")
                    print(f"🔍 DEBUG scrape: tickers_930_synced={self.tickers_930_synced}")
                    print(f"🔍 DEBUG scrape: unseen={unseen}")
                    if unseen:
                        threading.Thread(
                            target=self.add_tickers_to_930_watchlist,
                            args=(unseen,),
                            daemon=True
                        ).start()

                # Push to schedule watchlist
                if self.schedule_enabled:
                    unseen_sched = [t for t in new_tickers if t not in self.tickers_sched_synced]
                    if unseen_sched:
                        threading.Thread(
                            target=self.add_tickers_to_sched_watchlist,
                            args=(unseen_sched,),
                            daemon=True
                        ).start()

                # Trade any post-10:20 AM tickers individually
                if self.schedule_enabled and self.trades_placed and self.auto_trade_enabled.get():
                    eastern = pytz.timezone("America/New_York")
                    now = datetime.now(eastern)
                    current_time = now.hour * 60 + now.minute
                    trade_time = 10 * 60 + 20
                    end_time   = 11 * 60 + 0
                    if trade_time <= current_time < end_time:
                        for ticker in new_tickers:
                            if ticker not in self.tickers_sched_synced:
                                continue  # only trade tickers already pushed to TV
                            threading.Thread(
                                target=self.execute_single_trade,
                                args=(ticker,),
                                daemon=True
                            ).start()

            now_str = datetime.now().strftime("%I:%M %p")
            for ticker in filtered_tickers:
                if ticker not in self.ticker_timestamps:
                    self.ticker_timestamps[ticker] = now_str

            self.previous_tickers = current_ticker_set.copy()

            if self.is_running:
                existing_set = set(self.tickers)
                for t in filtered_tickers:
                    if t not in existing_set:
                        self.tickers.append(t)
            else:
                self.tickers = filtered_tickers
            self.refresh_ticker_display()
            
            if not self.tickers:
                print("WARNING: No tickers found!")
                print(f"Current URL: {self.driver.current_url}")
                with open('finviz_page_debug.html', 'w', encoding='utf-8') as f:
                    f.write(self.driver.page_source)
                print("Page source saved to finviz_page_debug.html")
            
        except Exception as e:
            print(f"Scrape error: {e}")
            import traceback
            traceback.print_exc()
            self.update_status("Scrape error", "red")
    
    def manual_refresh(self):
        """Manual refresh button"""
        if self.driver:
            self.update_status("Refreshing...", "orange")
            self.scrape_current_page()
            self.update_status("Auto-refresh ON" if self.is_running else "Connected", "green")

    def toggle_schedule_scan(self):
        self.schedule_enabled = not self.schedule_enabled

        if self.schedule_enabled:
            self.schedule_btn.config(text="Schedule Scan: ON", bg='#9C27B0')
            self.scheduled_tickers = {}
            self.tickers_sched_synced.clear()
            self.check_schedule_time()
        else:
            self.schedule_btn.config(text="Schedule Scan: OFF", bg='#9E9E9E')
            if self.schedule_check_id:
                self.root.after_cancel(self.schedule_check_id)
                self.schedule_check_id = None
            self.scheduled_tickers = {}

    def check_schedule_time(self):
        if not self.schedule_enabled:
            return

        eastern = pytz.timezone("America/New_York")
        now = datetime.now(eastern)
        current_time = now.hour * 60 + now.minute

        start_time  = 10 * 60 + 15   # 10:15 AM
        trade_time  = 10 * 60 + 20   # 10:20 AM — trade execution trigger
        end_time    = 11 * 60 + 0    # 11:00 AM — auto-shutoff

        # Auto-shutoff at 11:00 AM ET
        if current_time >= end_time:
            print("🔔 11:00 AM ET reached — auto-disabling Schedule Scan")
            self.schedule_enabled = False
            self.schedule_btn.config(text="Schedule Scan: OFF", bg='#9E9E9E')
            if self.schedule_check_id:
                self.root.after_cancel(self.schedule_check_id)
                self.schedule_check_id = None

            # Stop auto-refresh
            if self.is_running:
                self.is_running = False
                self.toggle_btn.config(text="Start Auto-Refresh", bg='#4CAF50')

            # Update status
            self.update_status("Scheduled scan complete", "green")

            # Auto-export JSON silently
            self.export_to_json_manual(silent=True)
            return

        # Start auto-refresh at 10:15 AM
        if start_time <= current_time < end_time:
            if current_time == start_time:
                self.trades_placed = False

            if not self.is_running and self.driver:
                self.auto_refresh_was_running = False
                self.refresh_interval = int(self.interval_var.get())
                self.is_running = True
                self.toggle_btn.config(text="Stop Auto-Refresh", bg='#f44336')
                self.update_status("Scheduled scan active", "green")
                self.auto_refresh_loop()

        # Fire trades at 10:20 AM
        if current_time >= trade_time and not self.trades_placed:
            if self.auto_trade_enabled.get():
                tickers_snapshot = list(self.tickers)
                threading.Thread(
                    target=self.execute_scheduled_trades,
                    args=(tickers_snapshot,),
                    daemon=True
                ).start()
            else:
                self.trades_placed = True  # prevent re-checking if auto-trade is off

        self.schedule_check_id = self.root.after(30000, self.check_schedule_time)

    def save_scheduled_tickers(self):
        """Save collected tickers to a JSON file with today's date including trigger price"""
        if not self.scheduled_tickers:
            return

        today = datetime.now().strftime("%m-%d-%Y")
        filename = f"Finviz_Tickers_{today}.json"

        script_dir = os.path.dirname(os.path.abspath(__file__))
        filepath = os.path.join(script_dir, filename)

        sorted_tickers = dict(sorted(self.scheduled_tickers.items()))

        data = {
            "date": today,
            "tickers": sorted_tickers
        }

        try:
            with open(filepath, 'w') as f:
                json.dump(data, f, indent=2)
            print(f"✓ Saved {len(self.scheduled_tickers)} tickers to {filename}")
            print(f"  File location: {filepath}")
        except Exception as e:
            print(f"✗ Error saving scheduled tickers: {e}")

    def export_to_json_manual(self, silent=False):
        if not self.ticker_timestamps and not self.tickers:
            if not silent:
                messagebox.showinfo("Export", "No tickers to export.")
            return

        today = datetime.now().strftime("%m-%d-%Y")
        filename = f"Finviz_Tickers_{today}.json"

        script_dir = os.path.dirname(os.path.abspath(__file__))
        filepath = os.path.join(script_dir, filename)

        all_known = set(self.ticker_timestamps.keys()) | set(self.tickers)
        tickers_dict = {}
        for ticker in sorted(all_known):
            entry = {'first_seen': self.ticker_timestamps.get(ticker, datetime.now().strftime("%I:%M %p"))}
            if ticker in self.scheduled_tickers:
                sched = self.scheduled_tickers[ticker]
                entry['first_seen'] = sched.get('first_seen', entry['first_seen'])
                if 'trigger_price' in sched:
                    entry['trigger_price'] = sched['trigger_price']
            tickers_dict[ticker] = entry

        data = {
            "date": today,
            "tickers": tickers_dict
        }

        try:
            with open(filepath, 'w') as f:
                json.dump(data, f, indent=2)
            print(f"✓ {'Auto-exported' if silent else 'Manual export'}: {len(tickers_dict)} tickers → {filename}")
            if not silent:
                messagebox.showinfo("Export Complete",
                    f"Exported {len(tickers_dict)} tickers to:\n{filepath}")
        except Exception as e:
            print(f"✗ Export error: {e}")
            if not silent:
                messagebox.showerror("Export Failed", str(e))

    def toggle_auto_refresh(self):
        """Toggle auto-refresh on/off"""
        if not self.driver:
            messagebox.showwarning("Warning", "Please login first!")
            return
        
        self.is_running = not self.is_running
        
        if self.is_running:
            self.refresh_interval = int(self.interval_var.get())
            self.toggle_btn.config(text="Stop Auto-Refresh", bg='#f44336')
            self.update_status("Auto-refresh ON", "green")
            self.auto_refresh_loop()
        else:
            self.toggle_btn.config(text="Start Auto-Refresh", bg='#4CAF50')
            self.update_status("Connected", "green")
    
    def auto_refresh_loop(self):
        """Auto-refresh loop"""
        if self.is_running and self.driver:
            try:
                self.scrape_current_page()
                self.root.after(self.refresh_interval * 1000, self.auto_refresh_loop)
            except Exception as e:
                print(f"Auto-refresh error: {e}")
                self.is_running = False
                self.toggle_btn.config(text="Start Auto-Refresh", bg='#4CAF50')
                self.update_status("Error - stopped", "red")
    
    def update_status(self, text, color):
        """Update status indicator"""
        colors = {
            'green': '#4CAF50',
            'red': '#f44336',
            'orange': '#FF9800',
            'gray': '#666'
        }
        self.status_indicator.config(fg=colors.get(color, colors['gray']))
        self.status_label.config(text=text)
    
    def review_ticker(self, ticker):
        """Mark ticker as reviewed on TradingView - copies to clipboard and toggles teal"""
        self.copy_to_clipboard(ticker)
        if ticker in self.reviewed_tickers:
            self.reviewed_tickers.discard(ticker)
        else:
            self.reviewed_tickers.add(ticker)
        self.refresh_ticker_display()
    
    def refresh_ticker_display(self):
        """Refresh the ticker list display - 3 columns per row, sorted alphabetically"""
        for widget in self.scrollable_frame.winfo_children():
            widget.destroy()
        
        #sorted_tickers = sorted(self.tickers)

        row = 0
        col = 0
        
        for ticker in self.tickers:
        #for ticker in sorted_tickers:
            if ticker in self.reviewed_tickers:
                frame_bg = '#00897B'
                label_bg = '#00897B'
                time_fg  = '#b2dfdb'
            else:
                frame_bg = '#3d3d3d'
                label_bg = '#3d3d3d'
                time_fg  = '#888888'
            
            frame = tk.Frame(self.scrollable_frame, bg=frame_bg, relief=tk.RAISED, bd=1)
            frame.grid(row=row, column=col, padx=5, pady=5, sticky='ew')

            top_row = tk.Frame(frame, bg=frame_bg)
            top_row.pack(fill=tk.X)

            label = tk.Label(top_row, text=ticker, font=('Arial', 12, 'bold'),
                        bg=label_bg, fg='white', anchor='w', width=8, cursor='hand2')
            label.pack(side=tk.LEFT, padx=10, pady=(8, 2))
            label.bind('<Button-1>', lambda e, t=ticker: self.review_ticker(t))
            
            delete_btn = tk.Button(top_row, text="🗑️", font=('Arial', 12),
                                command=lambda t=ticker: self.delete_ticker(t),
                                bg='#f44336', fg='white', relief=tk.FLAT,
                                width=3, cursor='hand2')
            delete_btn.pack(side=tk.RIGHT, padx=5, pady=(8, 2))

            ts = self.ticker_timestamps.get(ticker, "")
            time_label = tk.Label(frame, text=ts, font=('Arial', 8),
                                  bg=frame_bg, fg=time_fg, anchor='w')
            time_label.pack(side=tk.LEFT, padx=11, pady=(0, 5))
            
            col += 1
            if col >= 3:
                col = 0
                row += 1
        
        for i in range(3):
            self.scrollable_frame.grid_columnconfigure(i, weight=1, uniform='col')
        
        self.stats_label.config(text=f"Total Tickers: {len(self.tickers)}")
    
    def delete_ticker(self, ticker):
        """Delete a specific ticker and copy to clipboard"""
        if ticker in self.tickers:
            self.copy_to_clipboard(ticker)
            self.tickers.remove(ticker)
            self.deleted_tickers.add(ticker)
            self.previous_tickers.discard(ticker)
            self.refresh_ticker_display()
            
            original_status = self.status_label.cget("text")
            self.status_label.config(text=f"Copied: {ticker}")
            self.root.after(2000, lambda: self.status_label.config(text=original_status))
    
    def copy_to_clipboard(self, text):
        """Copy text to clipboard"""
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.root.update()
        except Exception as e:
            print(f"Clipboard error: {e}")
    
    def clear_all(self):
        """Clear all tickers"""
        if messagebox.askyesno("Confirm", "Delete all tickers?"):
            self.deleted_tickers.update(self.tickers)
            self.previous_tickers.clear()
            self.tickers = []
            self.refresh_ticker_display()

    def reset_gui(self):
        """Reset all GUI caches - deleted tickers and reviewed (teal) tickers"""
        del_count = len(self.deleted_tickers)
        rev_count = len(self.reviewed_tickers)
        self.deleted_tickers.clear()
        self.reviewed_tickers.clear()
        self.ticker_timestamps.clear()

        original_status = self.status_label.cget("text")
        self.status_label.config(text=f"Reset {del_count} deleted, {rev_count} reviewed")
        self.root.after(2000, lambda: self.status_label.config(text=original_status))
        self.refresh_ticker_display()
            
    def save_window_geometry(self):
        """Save window position and size"""
        try:
            geometry = self.root.geometry()
            with open('finviz_window.json', 'w') as f:
                json.dump({'geometry': geometry}, f)
        except Exception as e:
            print(f"Failed to save window geometry: {e}")

    def load_window_geometry(self):
        """Load window position and size"""
        try:
            with open('finviz_window.json', 'r') as f:
                data = json.load(f)
                geometry = data.get('geometry')
                if geometry:
                    self.root.geometry(geometry)
                    return True
        except FileNotFoundError:
            pass
        except json.JSONDecodeError:
            try:
                import os
                os.remove('finviz_window.json')
                print("Removed corrupted geometry file")
            except:
                pass
        except Exception as e:
            print(f"Failed to load window geometry: {e}")
        return False

    def on_closing(self):
        """Handle window close"""
        self.is_running = False
        
        for window in self.notification_windows[:]:
            try:
                window.destroy()
            except:
                pass
        
        if self.driver:
            self.driver.quit()
        self.save_window_geometry()
        self.root.destroy()
    
    def toggle_auto_trade(self):
        """Handle auto-trade toggle with confirmation"""
        if self.auto_trade_enabled.get():
            response = messagebox.askyesno(
                "⚠️ Enable Auto-Trading?",
                "WARNING: This will automatically place REAL trades!\n\n"
                f"Settings:\n"
                f"• Investment per trade: ${self.INVESTMENT_AMOUNT:,.2f}\n"
                f"• Profit Target: +{self.PROFIT_TARGET_PCT}%\n"
                f"• Stop Loss: -{self.STOP_LOSS_PCT}%\n"
                f"• Slippage Cap: {self.SLIPPAGE_CAP_PCT}%\n\n"
                "Entry Method:\n"
                "• READY  = Body High of Day (frozen at 10:20 AM)\n"
                "• SET    = Wait for 5-min candle to CLOSE ≥ trigger\n"
                "• GO     = Limit buy at candle close + slippage cap\n\n"
                "Trades execute after 10:20 AM scan completes.\n"
                "Watchers run until 11:00 AM ET.\n\n"
                "⚠️ DUPLICATE PREVENTION: Won't trade tickers you already hold!\n\n"
                "Are you sure you want to enable auto-trading?",
                icon='warning'
            )
            if response:
                self.trade_status_label.config(text="ENABLED", fg='#4CAF50')
                print("⚠️ AUTO-TRADING ENABLED")
            else:
                self.auto_trade_enabled.set(False)
        else:
            self.trade_status_label.config(text="DISABLED", fg='#666')
            print("AUTO-TRADING DISABLED")
    
    def create_widgets(self):
        """Create GUI widgets"""
        header = tk.Label(self.root, text="Finviz Screener + Auto-Trader", 
                         font=('Arial', 16, 'bold'), bg='#1e1e1e', fg='white')
        header.pack(pady=10)
        
        control_frame = tk.Frame(self.root, bg='#1e1e1e')
        control_frame.pack(pady=5)
        
        self.login_btn = tk.Button(control_frame, text="Login & Setup", 
                              command=self.setup_scraper,
                              bg='#2196F3', fg='white', font=('Arial', 11, 'bold'),
                              relief=tk.FLAT, padx=15, pady=5)
        self.login_btn.pack(side=tk.LEFT, padx=5)
        
        self.toggle_btn = tk.Button(control_frame, text="Start Auto-Refresh", 
                              command=self.toggle_auto_refresh,
                              bg='#4CAF50', fg='white', font=('Arial', 11, 'bold'),
                              relief=tk.FLAT, padx=15, pady=5, state=tk.DISABLED)
        self.toggle_btn.pack(side=tk.LEFT, padx=5)
        
        self.manual_btn = tk.Button(control_frame, text="Refresh Now",
                              command=self.manual_refresh,
                              bg='#FF9800', fg='white', font=('Arial', 11, 'bold'),
                              relief=tk.FLAT, padx=15, pady=5, state=tk.DISABLED)
        self.manual_btn.pack(side=tk.LEFT, padx=5)

        self.schedule_btn = tk.Button(control_frame, text="Schedule Scan: OFF",
                              command=self.toggle_schedule_scan,
                              bg='#9E9E9E', fg='white', font=('Arial', 11, 'bold'),
                              relief=tk.FLAT, padx=15, pady=5)
        self.schedule_btn.pack(side=tk.LEFT, padx=5)
        
        self.schedule_930_btn = tk.Button(control_frame, text="9:30 Watch: OFF",
                              command=self.toggle_930_scan,
                              bg='#9E9E9E', fg='white', font=('Arial', 11, 'bold'),
                              relief=tk.FLAT, padx=15, pady=5)
        self.schedule_930_btn.pack(side=tk.LEFT, padx=5)
        
        # AUTO-TRADE TOGGLE FRAME
        trade_frame = tk.Frame(self.root, bg='#1e1e1e', relief=tk.RAISED, bd=2)
        trade_frame.pack(pady=10, padx=10, fill=tk.X)
        
        trade_label = tk.Label(trade_frame, text="⚠️ AUTO-TRADING:", 
                              font=('Arial', 11, 'bold'), bg='#1e1e1e', fg='#FF5722')
        trade_label.pack(side=tk.LEFT, padx=10)
        
        self.trade_toggle = tk.Checkbutton(trade_frame, text="Enable Auto-Trade",
                                          variable=self.auto_trade_enabled,
                                          bg='#1e1e1e', fg='white', 
                                          selectcolor='#2d2d2d',
                                          font=('Arial', 10, 'bold'),
                                          command=self.toggle_auto_trade)
        self.trade_toggle.pack(side=tk.LEFT, padx=5)
        
        self.trade_status_label = tk.Label(trade_frame, text="DISABLED", 
                                           font=('Arial', 10, 'bold'), 
                                           bg='#1e1e1e', fg='#666')
        self.trade_status_label.pack(side=tk.LEFT, padx=10)
        
        settings_label = tk.Label(trade_frame,
                                 text=f"${self.INVESTMENT_AMOUNT}/trade | +{self.PROFIT_TARGET_PCT}% TP | -{self.STOP_LOSS_PCT}% SL | Candle Close Confirm | Ready/Set/Go",
                                 font=('Arial', 9), bg='#1e1e1e', fg='#00bcd4')
        settings_label.pack(side=tk.LEFT, padx=10)
        
        status_frame = tk.Frame(self.root, bg='#1e1e1e')
        status_frame.pack(pady=5)
        
        self.status_indicator = tk.Label(status_frame, text="●", 
                                         font=('Arial', 16), bg='#1e1e1e', fg='#666')
        self.status_indicator.pack(side=tk.LEFT)
        
        self.status_label = tk.Label(status_frame, text="Not connected", 
                                     font=('Arial', 10), bg='#1e1e1e', fg='#888')
        self.status_label.pack(side=tk.LEFT, padx=5)
        
        interval_frame = tk.Frame(self.root, bg='#1e1e1e')
        interval_frame.pack(pady=5)
        
        tk.Label(interval_frame, text="Refresh every:", 
                bg='#1e1e1e', fg='white', font=('Arial', 9)).pack(side=tk.LEFT)
        
        self.interval_var = tk.StringVar(value="10")
        interval_spinbox = tk.Spinbox(interval_frame, from_=5, to=60, 
                                     textvariable=self.interval_var,
                                     width=5, font=('Arial', 9))
        interval_spinbox.pack(side=tk.LEFT, padx=5)
        
        tk.Label(interval_frame, text="seconds", 
                bg='#1e1e1e', fg='white', font=('Arial', 9)).pack(side=tk.LEFT)
        
        list_frame = tk.Frame(self.root, bg='#1e1e1e')
        list_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
        
        self.canvas = tk.Canvas(list_frame, bg='#2d2d2d', highlightthickness=0)
        scrollbar = ttk.Scrollbar(list_frame, orient="vertical", command=self.canvas.yview)
        self.scrollable_frame = tk.Frame(self.canvas, bg='#2d2d2d')
        
        self.scrollable_frame.bind(
            "<Configure>",
            lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        )
        
        self.canvas.create_window((0, 0), window=self.scrollable_frame, anchor="nw")
        self.canvas.configure(yscrollcommand=scrollbar.set)
        
        self.canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        
        self.stats_label = tk.Label(self.root, text=f"Total Tickers: {len(self.tickers)}", 
                                   font=('Arial', 10), bg='#1e1e1e', fg='#888')
        self.stats_label.pack(pady=5)
        
        bottom_btn_frame = tk.Frame(self.root, bg='#1e1e1e')
        bottom_btn_frame.pack(pady=5)

        clear_btn = tk.Button(bottom_btn_frame, text="Clear All",
                             command=self.clear_all,
                             bg='#f44336', fg='white', font=('Arial', 10),
                             relief=tk.FLAT, padx=15, pady=3)
        clear_btn.pack(side=tk.LEFT, padx=5)

        reset_gui_btn = tk.Button(bottom_btn_frame, text="Reset GUI",
                             command=self.reset_gui,
                             bg='#607D8B', fg='white', font=('Arial', 10),
                             relief=tk.FLAT, padx=15, pady=3)
        reset_gui_btn.pack(side=tk.LEFT, padx=5)

        export_btn = tk.Button(bottom_btn_frame, text="Export to JSON",
                             command=self.export_to_json_manual,
                             bg='#FF9800', fg='white', font=('Arial', 10),
                             relief=tk.FLAT, padx=15, pady=3)
        export_btn.pack(side=tk.LEFT, padx=5)
        
        self.refresh_ticker_display()
        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)


if __name__ == "__main__":
    root = tk.Tk()
    app = FinvizScraperGUI(root)
    root.mainloop()

    # This creates a folder called finviz_env with an isolated Python environment.
        #python -m venv finviz_env
            
    # Now install selenium and webdriver-manager only in this isolated environment:
        # pip install selenium webdriver-manager
        
    # Navigate to folder:
        #cd "C:\Users\User\Documents\X\Apps\Stock Screener Pro"
        
    #ACTIVATE THE VIRTUAL ENVIRONMENT
        # finviz_env\Scripts\activate
        # Your command prompt should now show **(finviz_env)** at the beginning:
        # (finviz_env) C:\Users\User\Documents\X\Apps\Stock Screener Pro>
        
    # When done, deactivate (optional):
        # deactivate
        
    # 2-factor authenticator information for tradingview
    # NVYK9eTR
    # zM5AmZnf
    # CDX6rFwz
    # xD9vfMr6
    # tvrimJxn
    # VRhY74Pv