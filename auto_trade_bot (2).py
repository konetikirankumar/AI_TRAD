"""
╔══════════════════════════════════════════════════════════════════════╗
║       NSE AUTO TRADING BOT — Full Buy & Sell Automation             ║
║       Broker: Zerodha Kite | Upstox | Angel One                     ║
║       Mode: PAPER TRADE (safe) → switch to LIVE when ready          ║
╚══════════════════════════════════════════════════════════════════════╝

SETUP:
    pip install yfinance pandas numpy ta colorama tabulate schedule \
                kiteconnect upstox-python-sdk smartapi-python pyotp requests

PAPER TRADE (default — NO real money):
    python auto_trade_bot.py

LIVE TRADE (real money — configure API keys first!):
    python auto_trade_bot.py --live --broker zerodha

MONITOR only (no new trades):
    python auto_trade_bot.py --monitor
"""

import os, sys, time, csv, json, logging, argparse, threading
import importlib.util                                   # ← explicit import fixes the error
from datetime import datetime, date, timedelta
from typing import Optional, Dict, List



import sys
import io

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8')

import logging

handler = logging.StreamHandler(sys.stdout)
handler.setLevel(logging.INFO)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)s  %(message)s",
    handlers=[handler]
)

# ─── Package check ────────────────────────────────────────────────
REQUIRED = ["yfinance","pandas","numpy","ta","colorama","tabulate","schedule","requests","pyotp"]
missing = [p for p in REQUIRED if importlib.util.find_spec(p) is None]
if missing:
    print(f"\n❌ Install missing packages:")
    print(f"   pip install {' '.join(missing)}\n")
    sys.exit(1)

import yfinance as yf
import pandas as pd
import numpy as np
import ta, schedule, requests, pyotp
from colorama import Fore, Style, init
from tabulate import tabulate

init(autoreset=True)

# ══════════════════════════════════════════════════════════════════
#   ⚙️  MASTER CONFIGURATION — EDIT THIS SECTION
# ══════════════════════════════════════════════════════════════════

CONFIG = {
    # ── Mode ────────────────────────────────────────────────────
    "PAPER_TRADE":    True,          # ✅ TRUE = safe simulation | FALSE = real orders
    "BROKER":         "zerodha",     # "zerodha" | "upstox" | "angel"

    # ── Zerodha Kite API ────────────────────────────────────────
    "ZERODHA": {
        "API_KEY":     "YOUR_API_KEY_HERE",
        "API_SECRET":  "YOUR_API_SECRET_HERE",
        "ACCESS_TOKEN":"YOUR_ACCESS_TOKEN_HERE",   # Get daily via login flow
        "USER_ID":     "YOUR_USER_ID_HERE",
        "TOTP_SECRET": "YOUR_TOTP_SECRET_HERE",    # For auto-login
    },

    # ── Upstox API ──────────────────────────────────────────────
    "UPSTOX": {
        "API_KEY":     "YOUR_API_KEY_HERE",
        "API_SECRET":  "YOUR_API_SECRET_HERE",
        "REDIRECT_URI":"http://localhost:5000/callback",
        "ACCESS_TOKEN":"YOUR_ACCESS_TOKEN_HERE",
    },

    # ── Angel One SmartAPI ──────────────────────────────────────
    "ANGEL": {
        "API_KEY":     "YOUR_API_KEY_HERE",
        "CLIENT_ID":   "YOUR_CLIENT_ID_HERE",
        "PASSWORD":    "YOUR_PASSWORD_HERE",
        "TOTP_SECRET": "YOUR_TOTP_SECRET_HERE",
    },

    # ── Capital & Risk ───────────────────────────────────────────
    "CAPITAL":            200000,    # Total trading capital (₹)
    "RISK_PER_TRADE_PCT": 1.5,       # Max risk per trade (% of capital)
    "MAX_OPEN_TRADES":    3,         # Max simultaneous open positions
    "MAX_DAILY_LOSS_PCT": 3.0,       # Stop trading if daily loss > 3%

    # ── Entry Filters ────────────────────────────────────────────
    "RSI_MIN":            52,
    "RSI_MAX":            70,
    "MIN_VOLUME_MULTI":   1.5,       # Volume must be 1.5x average
    "RISK_REWARD_MIN":    2.0,
    "MIN_PRICE":          50,
    "MAX_PRICE":          20000,

    # ── Scan Settings ────────────────────────────────────────────
    "SCAN_INTERVAL_MIN":  1,        # Scan every N minutes
    "INTERVAL":           "1m",      # Candle interval
    "SCAN_LIST": [
        "RELIANCE","TCS","HDFCBANK","INFY","ICICIBANK",
        "HINDUNILVR","ITC","SBIN","BHARTIARTL","KOTAKBANK",
        "LT","AXISBANK","ASIANPAINT","MARUTI","SUNPHARMA",
        "TITAN","WIPRO","BAJFINANCE","TECHM","POWERGRID",
        "NTPC","ONGC","JSWSTEEL","TATAMOTORS","ADANIPORTS",
        "BEL","HAL","DIXON","ZOMATO","DRREDDY",
        "CIPLA","HCLTECH","EICHERMOT","HEROMOTOCO","NESTLEIND",
        "TATASTEEL","HINDALCO","VEDL","COALINDIA","M&M",
    ],

    # ── Timing ───────────────────────────────────────────────────
    "TRADE_START_TIME":   "09:30",   # Start entering trades
    "TRADE_STOP_TIME":    "13:00",   # Stop entering NEW trades
    "EXIT_ALL_TIME":      "15:10",   # Force exit ALL positions
    "SCAN_START_TIME":    "09:20",   # Start scanning

    # ── SL / Target ──────────────────────────────────────────────
    "SL_ATR_MULT":        1.2,       # Stop Loss = Entry - (1.2 × ATR)
    "TRAIL_SL_AFTER_T1":  True,      # Move SL to breakeven after T1

    # ── Notifications (optional) ─────────────────────────────────
    "TELEGRAM_ENABLED":   False,
    "TELEGRAM_TOKEN":     "YOUR_BOT_TOKEN",
    "TELEGRAM_CHAT_ID":   "YOUR_CHAT_ID",
}

# ══════════════════════════════════════════════════════════════════
#   LOGGING SETUP
# ══════════════════════════════════════════════════════════════════

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)s  %(message)s",
    handlers=[
        logging.FileHandler(f"trade_log_{date.today()}.log"),
        logging.StreamHandler(sys.stdout),
    ]
)
log = logging.getLogger("AutoBot")

# ══════════════════════════════════════════════════════════════════
#   STATE MANAGER
# ══════════════════════════════════════════════════════════════════

class State:
    """Tracks open/closed trades and daily P&L"""

    def __init__(self):
        self.open_trades:  Dict[str, dict] = {}   # symbol → trade info
        self.closed_trades: List[dict]     = []
        self.daily_pnl:    float           = 0.0
        self.daily_loss:   float           = 0.0
        self.lock = threading.Lock()
        self.load()

    def load(self):
        """Load state from JSON file (persists across restarts)"""
        state_file = f"state_{date.today()}.json"
        if os.path.exists(state_file):
            try:
                with open(state_file) as f:
                    data = json.load(f)
                self.open_trades  = data.get("open_trades", {})
                self.closed_trades= data.get("closed_trades", [])
                self.daily_pnl    = data.get("daily_pnl", 0.0)
                self.daily_loss   = data.get("daily_loss", 0.0)
                log.info(f"State loaded: {len(self.open_trades)} open positions, P&L ₹{self.daily_pnl:.2f}")
            except Exception as e:
                log.warning(f"Could not load state: {e}")

    def save(self):
        state_file = f"state_{date.today()}.json"
        with open(state_file, "w") as f:
            json.dump({
                "open_trades":   self.open_trades,
                "closed_trades": self.closed_trades,
                "daily_pnl":     self.daily_pnl,
                "daily_loss":    self.daily_loss,
            }, f, indent=2)

    def add_trade(self, symbol: str, trade: dict):
        with self.lock:
            self.open_trades[symbol] = trade
            self.save()

    def close_trade(self, symbol: str, exit_price: float, reason: str):
        with self.lock:
            if symbol not in self.open_trades:
                return
            trade = self.open_trades.pop(symbol)
            pnl   = (exit_price - trade["entry"]) * trade["qty"]
            trade.update({"exit_price": exit_price, "exit_reason": reason,
                          "pnl": round(pnl, 2), "exit_time": now_str()})
            self.closed_trades.append(trade)
            self.daily_pnl  += pnl
            if pnl < 0:
                self.daily_loss += abs(pnl)
            self.save()
            return pnl

    def already_traded(self, symbol: str) -> bool:
        """Avoid re-entering a symbol already traded today"""
        if symbol in self.open_trades:
            return True
        return any(t["symbol"] == symbol for t in self.closed_trades)

    def can_open_trade(self) -> bool:
        return len(self.open_trades) < CONFIG["MAX_OPEN_TRADES"]

    def daily_loss_limit_hit(self) -> bool:
        limit = CONFIG["CAPITAL"] * CONFIG["MAX_DAILY_LOSS_PCT"] / 100
        return self.daily_loss >= limit

state = State()

# ══════════════════════════════════════════════════════════════════
#   BROKER ADAPTERS
# ══════════════════════════════════════════════════════════════════

class PaperBroker:
    """Simulates order execution with no real money"""
    name = "PAPER TRADE"

    def buy(self, symbol: str, qty: int, price: float) -> dict:
        order_id = f"PAPER-{symbol}-{int(time.time())}"
        log.info(f"PAPER BUY  | {symbol} × {qty} @ ₹{price:.2f} | OrderID: {order_id}")
        return {"order_id": order_id, "status": "COMPLETE", "price": price}

    def sell(self, symbol: str, qty: int, price: float, reason: str = "") -> dict:
        order_id = f"PAPER-{symbol}-SELL-{int(time.time())}"
        log.info(f" PAPER SELL | {symbol} × {qty} @ ₹{price:.2f} | Reason: {reason} | OrderID: {order_id}")
        return {"order_id": order_id, "status": "COMPLETE", "price": price}

    def place_sl_order(self, symbol: str, qty: int, sl_price: float) -> dict:
        order_id = f"PAPER-SL-{symbol}-{int(time.time())}"
        log.info(f"PAPER SL   | {symbol} × {qty} SL @ ₹{sl_price:.2f}")
        return {"order_id": order_id, "status": "PENDING", "price": sl_price}

    def get_ltp(self, symbol: str) -> Optional[float]:
        return fetch_ltp(symbol)

    def get_positions(self) -> list:
        return list(state.open_trades.values())

    def cancel_order(self, order_id: str):
        log.info(f" PAPER CANCEL | {order_id}")


class ZerodhaBroker:
    """Zerodha Kite Connect integration"""
    name = "ZERODHA LIVE"

    def __init__(self):
        try:
            from kiteconnect import KiteConnect
            self.kite = KiteConnect(api_key=CONFIG["ZERODHA"]["API_KEY"])
            self.kite.set_access_token(CONFIG["ZERODHA"]["ACCESS_TOKEN"])
            log.info("✅ Zerodha Kite connected")
        except ImportError:
            log.error("kiteconnect not installed. Run: pip install kiteconnect")
            sys.exit(1)
        except Exception as e:
            log.error(f"Zerodha connection failed: {e}")
            sys.exit(1)

    def _symbol(self, s: str) -> str:
        return s  # NSE symbols used directly in Zerodha

    def buy(self, symbol: str, qty: int, price: float) -> dict:
        try:
            order_id = self.kite.place_order(
                tradingsymbol=self._symbol(symbol),
                exchange="NSE",
                transaction_type="BUY",
                quantity=qty,
                order_type="MARKET",
                product="MIS",       # MIS = Intraday
                variety="regular",
            )
            log.info(f"✅ LIVE BUY  | {symbol} × {qty} | OrderID: {order_id}")
            return {"order_id": order_id, "status": "COMPLETE", "price": price}
        except Exception as e:
            log.error(f"Buy order failed {symbol}: {e}")
            return {"order_id": None, "status": "FAILED"}

    def sell(self, symbol: str, qty: int, price: float, reason: str = "") -> dict:
        try:
            order_id = self.kite.place_order(
                tradingsymbol=self._symbol(symbol),
                exchange="NSE",
                transaction_type="SELL",
                quantity=qty,
                order_type="MARKET",
                product="MIS",
                variety="regular",
            )
            log.info(f"✅ LIVE SELL | {symbol} × {qty} | Reason: {reason} | OrderID: {order_id}")
            return {"order_id": order_id, "status": "COMPLETE", "price": price}
        except Exception as e:
            log.error(f"Sell order failed {symbol}: {e}")
            return {"order_id": None, "status": "FAILED"}

    def place_sl_order(self, symbol: str, qty: int, sl_price: float) -> dict:
        try:
            order_id = self.kite.place_order(
                tradingsymbol=self._symbol(symbol),
                exchange="NSE",
                transaction_type="SELL",
                quantity=qty,
                order_type="SL-M",
                trigger_price=sl_price,
                product="MIS",
                variety="regular",
            )
            log.info(f"✅ SL ORDER  | {symbol} × {qty} SL @ ₹{sl_price} | OrderID: {order_id}")
            return {"order_id": order_id, "status": "PENDING"}
        except Exception as e:
            log.error(f"SL order failed {symbol}: {e}")
            return {"order_id": None, "status": "FAILED"}

    def get_ltp(self, symbol: str) -> Optional[float]:
        try:
            data = self.kite.ltp(f"NSE:{symbol}")
            return data[f"NSE:{symbol}"]["last_price"]
        except Exception:
            return fetch_ltp(symbol)

    def cancel_order(self, order_id: str):
        try:
            self.kite.cancel_order(order_id=order_id, variety="regular")
            log.info(f"✅ Order cancelled: {order_id}")
        except Exception as e:
            log.warning(f"Cancel failed {order_id}: {e}")

    def get_positions(self) -> list:
        try:
            pos = self.kite.positions()
            return pos.get("day", [])
        except Exception:
            return []


class UpstoxBroker:
    """Upstox API v2 integration"""
    name = "UPSTOX LIVE"

    def __init__(self):
        try:
            import upstox_client
            config = upstox_client.Configuration()
            config.access_token = CONFIG["UPSTOX"]["ACCESS_TOKEN"]
            self.api = upstox_client.OrderApi(upstox_client.ApiClient(config))
            self.mkt = upstox_client.MarketQuoteApi(upstox_client.ApiClient(config))
            log.info("✅ Upstox connected")
        except ImportError:
            log.error("upstox-python-sdk not installed. Run: pip install upstox-python-sdk")
            sys.exit(1)

    def _isin(self, symbol: str) -> str:
        return f"NSE_EQ|{symbol}"

    def buy(self, symbol: str, qty: int, price: float) -> dict:
        try:
            import upstox_client
            req = upstox_client.PlaceOrderRequest(
                quantity=qty,
                product="I",                 # I = Intraday
                validity="DAY",
                price=0,
                instrument_token=self._isin(symbol),
                order_type="MARKET",
                transaction_type="BUY",
                disclosed_quantity=0,
                trigger_price=0,
                is_amo=False,
            )
            resp = self.api.place_order(req, api_version="2.0")
            log.info(f"✅ UPSTOX BUY | {symbol} × {qty} | OrderID: {resp.data.order_id}")
            return {"order_id": resp.data.order_id, "status": "COMPLETE", "price": price}
        except Exception as e:
            log.error(f"Upstox buy failed {symbol}: {e}")
            return {"order_id": None, "status": "FAILED"}

    def sell(self, symbol: str, qty: int, price: float, reason: str = "") -> dict:
        try:
            import upstox_client
            req = upstox_client.PlaceOrderRequest(
                quantity=qty, product="I", validity="DAY",
                price=0, instrument_token=self._isin(symbol),
                order_type="MARKET", transaction_type="SELL",
                disclosed_quantity=0, trigger_price=0, is_amo=False,
            )
            resp = self.api.place_order(req, api_version="2.0")
            log.info(f"✅ UPSTOX SELL | {symbol} × {qty} | Reason: {reason}")
            return {"order_id": resp.data.order_id, "status": "COMPLETE", "price": price}
        except Exception as e:
            log.error(f"Upstox sell failed {symbol}: {e}")
            return {"order_id": None, "status": "FAILED"}

    def place_sl_order(self, symbol: str, qty: int, sl_price: float) -> dict:
        try:
            import upstox_client
            req = upstox_client.PlaceOrderRequest(
                quantity=qty, product="I", validity="DAY",
                price=0, instrument_token=self._isin(symbol),
                order_type="SL-M", transaction_type="SELL",
                disclosed_quantity=0, trigger_price=sl_price, is_amo=False,
            )
            resp = self.api.place_order(req, api_version="2.0")
            log.info(f"✅ UPSTOX SL | {symbol} SL @ ₹{sl_price}")
            return {"order_id": resp.data.order_id, "status": "PENDING"}
        except Exception as e:
            log.error(f"Upstox SL failed {symbol}: {e}")
            return {"order_id": None, "status": "FAILED"}

    def get_ltp(self, symbol: str) -> Optional[float]:
        try:
            resp = self.mkt.get_market_quote_ltp(
                symbol=self._isin(symbol), api_version="2.0"
            )
            return resp.data[self._isin(symbol)].last_price
        except Exception:
            return fetch_ltp(symbol)

    def cancel_order(self, order_id: str):
        try:
            self.api.cancel_order(order_id=order_id, api_version="2.0")
        except Exception as e:
            log.warning(f"Cancel failed {order_id}: {e}")

    def get_positions(self) -> list:
        return list(state.open_trades.values())


class AngelBroker:
    """Angel One SmartAPI integration"""
    name = "ANGEL LIVE"

    def __init__(self):
        try:
            from SmartApi import SmartConnect
            totp = pyotp.TOTP(CONFIG["ANGEL"]["TOTP_SECRET"]).now()
            self.obj = SmartConnect(api_key=CONFIG["ANGEL"]["API_KEY"])
            data = self.obj.generateSession(
                CONFIG["ANGEL"]["CLIENT_ID"],
                CONFIG["ANGEL"]["PASSWORD"],
                totp
            )
            self.token = data["data"]["jwtToken"]
            log.info("✅ Angel One SmartAPI connected")
        except ImportError:
            log.error("smartapi-python not installed. Run: pip install smartapi-python")
            sys.exit(1)
        except Exception as e:
            log.error(f"Angel connection failed: {e}")
            sys.exit(1)

    def buy(self, symbol: str, qty: int, price: float) -> dict:
        try:
            params = {
                "variety": "NORMAL",
                "tradingsymbol": symbol,
                "symboltoken": self._get_token(symbol),
                "transactiontype": "BUY",
                "exchange": "NSE",
                "ordertype": "MARKET",
                "producttype": "INTRADAY",
                "duration": "DAY",
                "quantity": qty,
                "price": "0",
            }
            resp = self.obj.placeOrder(params)
            log.info(f"✅ ANGEL BUY | {symbol} × {qty} | OrderID: {resp['data']['orderid']}")
            return {"order_id": resp['data']['orderid'], "status": "COMPLETE", "price": price}
        except Exception as e:
            log.error(f"Angel buy failed {symbol}: {e}")
            return {"order_id": None, "status": "FAILED"}

    def sell(self, symbol: str, qty: int, price: float, reason: str = "") -> dict:
        try:
            params = {
                "variety": "NORMAL",
                "tradingsymbol": symbol,
                "symboltoken": self._get_token(symbol),
                "transactiontype": "SELL",
                "exchange": "NSE",
                "ordertype": "MARKET",
                "producttype": "INTRADAY",
                "duration": "DAY",
                "quantity": qty,
                "price": "0",
            }
            resp = self.obj.placeOrder(params)
            log.info(f"✅ ANGEL SELL | {symbol} × {qty} | Reason: {reason}")
            return {"order_id": resp['data']['orderid'], "status": "COMPLETE", "price": price}
        except Exception as e:
            log.error(f"Angel sell failed {symbol}: {e}")
            return {"order_id": None, "status": "FAILED"}

    def place_sl_order(self, symbol: str, qty: int, sl_price: float) -> dict:
        try:
            params = {
                "variety": "STOPLOSS",
                "tradingsymbol": symbol,
                "symboltoken": self._get_token(symbol),
                "transactiontype": "SELL",
                "exchange": "NSE",
                "ordertype": "STOPLOSS_MARKET",
                "producttype": "INTRADAY",
                "duration": "DAY",
                "quantity": qty,
                "price": "0",
                "triggerprice": str(sl_price),
            }
            resp = self.obj.placeOrder(params)
            log.info(f"✅ ANGEL SL | {symbol} SL @ ₹{sl_price}")
            return {"order_id": resp['data']['orderid'], "status": "PENDING"}
        except Exception as e:
            log.error(f"Angel SL failed: {e}")
            return {"order_id": None, "status": "FAILED"}

    def get_ltp(self, symbol: str) -> Optional[float]:
        try:
            data = self.obj.ltpData("NSE", symbol, self._get_token(symbol))
            return float(data["data"]["ltp"])
        except Exception:
            return fetch_ltp(symbol)

    def _get_token(self, symbol: str) -> str:
        # You need to map symbol → token from Angel's instrument list
        # Download from: https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json
        return "0"  # Replace with actual token mapping

    def cancel_order(self, order_id: str):
        try:
            self.obj.cancelOrder(order_id, "NORMAL")
        except Exception as e:
            log.warning(f"Cancel failed {order_id}: {e}")

    def get_positions(self) -> list:
        return list(state.open_trades.values())


def get_broker(live: bool, broker_name: str):
    if not live:
        return PaperBroker()
    brokers = {"zerodha": ZerodhaBroker, "upstox": UpstoxBroker, "angel": AngelBroker}
    cls = brokers.get(broker_name.lower())
    if not cls:
        log.error(f"Unknown broker: {broker_name}")
        sys.exit(1)
    return cls()


# ══════════════════════════════════════════════════════════════════
#   NSE → YAHOO FINANCE SYMBOL MAP  (fixes 404 / Not Found errors)
# ══════════════════════════════════════════════════════════════════

SYMBOL_MAP: Dict[str, str] = {
    # Special characters
    "M&M":          "M%26M",
    # Nykaa trades under FSN on Yahoo Finance
    "NYKAA":        "FSN",
    # Common alternates — add more if you hit 404s
    "MCDOWELL-N":   "MCDOWELLSONS",
}

FALLBACK_SUFFIX = [".NS", ".BO"]   # try NSE first, then BSE

def resolve_ticker(symbol: str) -> str:
    """Return correct Yahoo Finance base ticker for an NSE symbol."""
    return SYMBOL_MAP.get(symbol.upper(), symbol)


def fetch_ltp(symbol: str) -> Optional[float]:
    """Fetch last traded price; tries .NS then .BO; silences yfinance logs."""
    import logging as _l
    _l.getLogger("yfinance").setLevel(_l.CRITICAL)
    base = resolve_ticker(symbol)
    for sfx in FALLBACK_SUFFIX:
        try:
            df = yf.Ticker(base + sfx).history(period="1d", interval="1m")
            if not df.empty:
                return float(df["Close"].iloc[-1])
        except Exception:
            continue
    return None


def fetch_candles(symbol: str) -> Optional[pd.DataFrame]:
    """Download OHLCV candles; tries .NS then .BO; silences yfinance errors."""
    import logging as _l
    _l.getLogger("yfinance").setLevel(_l.CRITICAL)
    base = resolve_ticker(symbol)
    for sfx in FALLBACK_SUFFIX:
        try:
            df = yf.download(
                base + sfx,
                period="1d",
                interval=CONFIG["INTERVAL"],
                progress=False,
                auto_adjust=True,
            )
            if df.empty or len(df) < 20:
                continue
            df.columns = [c[0].lower() if isinstance(c, tuple) else c.lower()
                          for c in df.columns]
            df.dropna(inplace=True)
            return df
        except Exception:
            continue
    return None   # Both suffixes failed — skip this symbol silently

def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    c, h, l, v = df["close"], df["high"], df["low"], df["volume"]
    df["ema9"]       = ta.trend.ema_indicator(c, 9)
    df["ema20"]      = ta.trend.ema_indicator(c, 20)
    df["ema50"]      = ta.trend.ema_indicator(c, min(50, len(df)-1))
    df["rsi"]        = ta.momentum.rsi(c, 14)
    macd             = ta.trend.MACD(c)
    df["macd"]       = macd.macd()
    df["macd_sig"]   = macd.macd_signal()
    df["macd_hist"]  = macd.macd_diff()
    df["vwap"]       = (c * v).cumsum() / v.cumsum()
    df["atr"]        = ta.volatility.average_true_range(h, l, c, 14)
    df["vol_avg"]    = v.rolling(20).mean()
    df["vol_ratio"]  = v / df["vol_avg"]
    bb               = ta.volatility.BollingerBands(c, 20, 2)
    df["bb_up"]      = bb.bollinger_hband()
    df["bb_lo"]      = bb.bollinger_lband()
    df["bb_mid"]     = bb.bollinger_mavg()
    return df

# ══════════════════════════════════════════════════════════════════
#   SIGNAL ENGINE
# ══════════════════════════════════════════════════════════════════

def generate_signal(symbol: str) -> Optional[dict]:
    df = fetch_candles(symbol)
    if df is None:
        return None
    df  = add_indicators(df)
    L   = df.iloc[-1]
    P   = df.iloc[-2]

    close     = float(L["close"])
    rsi       = float(L["rsi"])
    macd      = float(L["macd"])
    macd_sig  = float(L["macd_sig"])
    vwap      = float(L["vwap"])
    ema20     = float(L["ema20"])
    ema50     = float(L["ema50"])
    ema9      = float(L["ema9"])
    atr       = float(L["atr"])
    vol_ratio = float(L["vol_ratio"])

    if not (CONFIG["MIN_PRICE"] <= close <= CONFIG["MAX_PRICE"]):
        return None
    if any(np.isnan(x) for x in [rsi, macd, vwap, ema50, atr]):
        return None

    score   = 0
    reasons = []

    if close > ema50:                      score += 1
    if close > ema20:                      score += 1
    if ema9 > ema20 > ema50:
        score += 1; reasons.append("EMA bullish stack")

    if CONFIG["RSI_MIN"] <= rsi <= CONFIG["RSI_MAX"]:
        score += 2; reasons.append(f"RSI {rsi:.1f}")
    elif rsi > 70:
        score -= 2

    macd_cross = macd > macd_sig and float(P["macd"]) <= float(P["macd_sig"])
    if macd_cross:
        score += 2; reasons.append("MACD crossover")
    elif macd > macd_sig:
        score += 1; reasons.append("MACD bullish")

    if close > vwap:
        score += 1; reasons.append("Above VWAP")

    if vol_ratio >= CONFIG["MIN_VOLUME_MULTI"]:
        score += 2; reasons.append(f"Vol {vol_ratio:.1f}x avg")

    resistance = float(df["high"].rolling(20).max().iloc[-2])
    if close > resistance * 0.995:
        score += 1; reasons.append("Breakout")

    bb_width = (float(L["bb_up"]) - float(L["bb_lo"])) / float(L["bb_mid"]) if float(L["bb_mid"]) != 0 else 0
    if bb_width < 0.02:
        score -= 1

    # ── Calculate levels ────────────────────────────────────────
    entry   = close
    sl      = round(entry - CONFIG["SL_ATR_MULT"] * atr, 2)
    risk    = entry - sl
    target1 = round(entry + 2 * risk, 2)
    target2 = round(entry + 3 * risk, 2)
    rr      = round((target1 - entry) / risk, 2) if risk > 0 else 0

    max_risk = CONFIG["CAPITAL"] * CONFIG["RISK_PER_TRADE_PCT"] / 100
    qty      = max(1, int(max_risk / risk)) if risk > 0 else 0

    is_buy = (
        score >= 6 and
        close > ema50 and
        CONFIG["RSI_MIN"] <= rsi <= CONFIG["RSI_MAX"] and
        close > vwap and
        vol_ratio >= 1.3 and
        rr >= CONFIG["RISK_REWARD_MIN"] and
        qty >= 1
    )

    return {
        "symbol":  symbol,
        "signal":  "BUY" if is_buy else "SKIP",
        "score":   score,
        "entry":   round(entry, 2),
        "sl":      sl,
        "target1": target1,
        "target2": target2,
        "rr":      rr,
        "rsi":     round(rsi, 1),
        "vol_ratio": round(vol_ratio, 2),
        "qty":     qty,
        "reasons": reasons,
        "atr":     round(atr, 2),
    }

# ══════════════════════════════════════════════════════════════════
#   TRADE EXECUTOR
# ══════════════════════════════════════════════════════════════════

class TradeExecutor:
    def __init__(self, broker):
        self.broker = broker

    def open_trade(self, sig: dict):
        """Place buy order + immediate stop loss order"""
        symbol = sig["symbol"]

        # ── Checks ────────────────────────────────────────────────
        if state.already_traded(symbol):
            return
        if not state.can_open_trade():
            log.info(f"⛔ Max trades reached. Skipping {symbol}")
            return
        if state.daily_loss_limit_hit():
            log.warning("⛔ Daily loss limit hit. No new trades today.")
            return
        if not self._in_trade_window():
            return

        # ── Buy ───────────────────────────────────────────────────
        entry  = sig["entry"]
        qty    = sig["qty"]
        sl     = sig["sl"]
        t1     = sig["target1"]
        t2     = sig["target2"]

        buy_resp = self.broker.buy(symbol, qty, entry)
        if buy_resp["status"] == "FAILED":
            log.error(f"❌ Buy failed for {symbol}")
            return

        actual_entry = buy_resp.get("price", entry)

        # ── Place SL order ────────────────────────────────────────
        sl_resp = self.broker.place_sl_order(symbol, qty, sl)

        # ── Record trade ──────────────────────────────────────────
        trade = {
            "symbol":      symbol,
            "entry":       actual_entry,
            "sl":          sl,
            "target1":     t1,
            "target2":     t2,
            "qty":         qty,
            "buy_order":   buy_resp.get("order_id"),
            "sl_order":    sl_resp.get("order_id"),
            "t1_hit":      False,
            "time":        now_str(),
            "rsi":         sig["rsi"],
            "rr":          sig["rr"],
            "reasons":     sig["reasons"],
        }
        state.add_trade(symbol, trade)

        # ── Print ─────────────────────────────────────────────────
        print_buy_alert(trade)
        send_telegram(f"🟢 BUY {symbol} @ ₹{actual_entry} | SL ₹{sl} | T1 ₹{t1} | T2 ₹{t2} | Qty {qty}")

    def close_trade(self, symbol: str, reason: str):
        """Place sell order and record P&L"""
        if symbol not in state.open_trades:
            return
        trade = state.open_trades[symbol]
        ltp   = self.broker.get_ltp(symbol) or trade["entry"]
        qty   = trade["qty"]

        sell_resp = self.broker.sell(symbol, qty, ltp, reason)
        if sell_resp["status"] == "FAILED":
            log.error(f"❌ Sell failed for {symbol}")
            return

        exit_price = sell_resp.get("price", ltp)

        # Cancel pending SL order
        if trade.get("sl_order"):
            self.broker.cancel_order(trade["sl_order"])

        pnl = state.close_trade(symbol, exit_price, reason)
        print_sell_alert(symbol, trade["entry"], exit_price, qty, pnl, reason)
        send_telegram(
            f"{'🔴' if pnl < 0 else '🟢'} SELL {symbol} @ ₹{exit_price:.2f} | "
            f"P&L ₹{pnl:+.2f} | Reason: {reason}"
        )

    def monitor_positions(self):
        """Check all open positions for exit conditions"""
        for symbol, trade in list(state.open_trades.items()):
            ltp = self.broker.get_ltp(symbol)
            if ltp is None:
                continue

            entry = trade["entry"]
            sl    = trade["sl"]
            t1    = trade["target1"]
            t2    = trade["target2"]

            # ── Exit conditions ────────────────────────────────────
            if ltp <= sl:
                self.close_trade(symbol, "STOP LOSS HIT")

            elif ltp >= t2:
                self.close_trade(symbol, "TARGET 2 HIT ✅")

            elif ltp >= t1 and not trade.get("t1_hit"):
                # T1 hit — trail SL to breakeven
                trade["t1_hit"] = True
                if CONFIG["TRAIL_SL_AFTER_T1"]:
                    new_sl = entry + 0.002 * entry  # SL to breakeven + 0.2%
                    trade["sl"] = new_sl
                    state.save()
                    log.info(f"📈 {symbol} T1 HIT! SL trailed to ₹{new_sl:.2f}")
                    send_telegram(f"📈 {symbol} TARGET 1 HIT @ ₹{ltp:.2f} | SL moved to ₹{new_sl:.2f}")

            # ── Trailing stop after T1 ─────────────────────────────
            if trade.get("t1_hit"):
                trail_sl = ltp * 0.99   # 1% trailing
                if trail_sl > trade["sl"]:
                    trade["sl"] = round(trail_sl, 2)
                    state.save()

            pct = round((ltp - entry) / entry * 100, 2)
            log.info(f"  👁  {symbol}  LTP ₹{ltp:.2f}  Entry ₹{entry}  "
                     f"P&L {'+' if pct>=0 else ''}{pct}%  SL ₹{trade['sl']:.2f}")

    def exit_all(self, reason: str = "EOD EXIT"):
        """Force-exit all positions"""
        symbols = list(state.open_trades.keys())
        if not symbols:
            return
        log.warning(f"⏰ {reason} — Closing {len(symbols)} positions")
        for sym in symbols:
            self.close_trade(sym, reason)

    def _in_trade_window(self) -> bool:
        now = datetime.now().strftime("%H:%M")
        return CONFIG["TRADE_START_TIME"] <= now <= CONFIG["TRADE_STOP_TIME"]

# ══════════════════════════════════════════════════════════════════
#   SCANNER LOOP
# ══════════════════════════════════════════════════════════════════

def scan_and_trade(executor: TradeExecutor):
    """Full scan cycle"""
    now = datetime.now()
    now_s = now.strftime("%H:%M")

    print(Fore.GREEN + f"\n{'═'*60}")
    print(f"  🔍 SCAN @ {now.strftime('%H:%M:%S')}  |  "
          f"Open: {len(state.open_trades)}  |  "
          f"P&L: ₹{state.daily_pnl:+.2f}")
    print(f"{'═'*60}" + Style.RESET_ALL)

    # ── Mandatory exit after 3:10 PM ──────────────────────────────
    if now_s >= CONFIG["EXIT_ALL_TIME"]:
        executor.exit_all("3:10 PM FORCE EXIT — INTRADAY")
        return

    # ── Monitor existing positions ────────────────────────────────
    if state.open_trades:
        print(Fore.CYAN + "  📡 Monitoring open positions..." + Style.RESET_ALL)
        executor.monitor_positions()

    # ── Scan for new signals ──────────────────────────────────────
    if executor._in_trade_window() and state.can_open_trade() and not state.daily_loss_limit_hit():
        print(Fore.YELLOW + f"  🔎 Scanning {len(CONFIG['SCAN_LIST'])} stocks..." + Style.RESET_ALL)
        signals = []

        for sym in CONFIG["SCAN_LIST"]:
            if state.already_traded(sym):
                continue
            sig = generate_signal(sym)
            if sig and sig["signal"] == "BUY":
                signals.append(sig)
            time.sleep(0.3)   # Rate limit

        signals.sort(key=lambda x: x["score"], reverse=True)

        if signals:
            print(Fore.GREEN + f"  ✅ {len(signals)} BUY signals found!\n" + Style.RESET_ALL)
            for sig in signals[:CONFIG["MAX_OPEN_TRADES"]]:
                if not state.can_open_trade():
                    break
                executor.open_trade(sig)
        else:
            print(Fore.RED + "  ❌ No strong BUY signals this cycle." + Style.RESET_ALL)
    else:
        if state.daily_loss_limit_hit():
            print(Fore.RED + "  🛑 Daily loss limit hit. Trading paused." + Style.RESET_ALL)
        elif not executor._in_trade_window():
            print(Fore.YELLOW + f"  ⏰ Outside trade window ({CONFIG['TRADE_START_TIME']}–{CONFIG['TRADE_STOP_TIME']})" + Style.RESET_ALL)

    # ── Print position summary ────────────────────────────────────
    print_positions()

# ══════════════════════════════════════════════════════════════════
#   DISPLAY FUNCTIONS
# ══════════════════════════════════════════════════════════════════

def now_str(): return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

def print_buy_alert(trade: dict):
    sym = trade["symbol"]
    pnl_risk = round((trade["entry"] - trade["sl"]) * trade["qty"], 2)
    print(Fore.GREEN + Style.BRIGHT + f"""
  ╔═══════════════════════════════════════════════════╗
  ║  🟢 BUY ORDER PLACED — {sym:<25}      ║
  ╠═══════════════════════════════════════════════════╣
  ║  Entry  : ₹{trade['entry']:<10}  Qty   : {trade['qty']}          ║
  ║  SL     : ₹{trade['sl']:<10}  Max Risk: ₹{pnl_risk:<8}   ║
  ║  Target1: ₹{trade['target1']:<10}  R:R   : 1:{trade['rr']}        ║
  ║  Target2: ₹{trade['target2']:<10}                         ║
  ╚═══════════════════════════════════════════════════╝
    """ + Style.RESET_ALL)

def print_sell_alert(sym, entry, exit_p, qty, pnl, reason):
    color = Fore.GREEN if pnl >= 0 else Fore.RED
    emoji = "🟢" if pnl >= 0 else "🔴"
    print(color + Style.BRIGHT + f"""
  ╔════════════════════════════════════════════════════╗
  ║  {emoji} SOLD — {sym:<27}  {reason[:15]:<15}  ║
  ╠════════════════════════════════════════════════════╣
  ║  Entry  : ₹{entry:<10}  Exit: ₹{exit_p:<10}        ║
  ║  Qty    : {qty:<5}       P&L : ₹{pnl:+.2f}              ║
  ╚════════════════════════════════════════════════════╝
    """ + Style.RESET_ALL)

def print_positions():
    if not state.open_trades:
        return
    rows = []
    for sym, t in state.open_trades.items():
        rows.append([sym, f"₹{t['entry']}", f"₹{t['sl']}", f"₹{t['target1']}", f"₹{t['target2']}", t['qty'], t['time'][:16]])
    print(Fore.CYAN)
    print(tabulate(rows, headers=["STOCK","ENTRY","SL","T1","T2","QTY","TIME"],
                   tablefmt="rounded_outline"))
    print(Style.RESET_ALL)

def print_daily_summary():
    closed = state.closed_trades
    if not closed:
        print(Fore.YELLOW + "\n  No completed trades today." + Style.RESET_ALL)
        return

    wins   = [t for t in closed if t["pnl"] > 0]
    losses = [t for t in closed if t["pnl"] <= 0]
    total  = sum(t["pnl"] for t in closed)
    win_r  = round(len(wins) / len(closed) * 100) if closed else 0

    rows = [[t["symbol"], f"₹{t['entry']}", f"₹{t['exit_price']}", t["qty"],
             f"₹{t['pnl']:+.2f}", t["exit_reason"]] for t in closed]

    print(Fore.YELLOW + Style.BRIGHT + "\n  📋 DAILY TRADE SUMMARY\n" + Style.RESET_ALL)
    print(tabulate(rows, headers=["STOCK","ENTRY","EXIT","QTY","P&L","REASON"],
                   tablefmt="rounded_outline"))
    color = Fore.GREEN if total >= 0 else Fore.RED
    print(color + Style.BRIGHT + f"""
  ┌──────────────────────────────────────┐
  │  Total P&L  : ₹{total:+.2f}               
  │  Win Rate   : {win_r}% ({len(wins)}W / {len(losses)}L)      
  │  Trades     : {len(closed)}                        
  └──────────────────────────────────────┘
    """ + Style.RESET_ALL)
    save_daily_csv(closed)

def save_daily_csv(trades: list):
    fname = f"trades_{date.today()}.csv"
    with open(fname, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["symbol","entry","exit_price","qty","pnl","exit_reason","time","exit_time"])
        w.writeheader()
        for t in trades:
            w.writerow({k: t.get(k,"") for k in w.fieldnames})
    log.info(f"📁 Trade log saved → {fname}")

# ══════════════════════════════════════════════════════════════════
#   TELEGRAM NOTIFICATIONS
# ══════════════════════════════════════════════════════════════════

def send_telegram(msg: str):
    if not CONFIG["TELEGRAM_ENABLED"]:
        return
    try:
        url = f"https://api.telegram.org/bot{CONFIG['TELEGRAM_TOKEN']}/sendMessage"
        requests.post(url, data={"chat_id": CONFIG["TELEGRAM_CHAT_ID"], "text": msg}, timeout=5)
    except Exception:
        pass

# ══════════════════════════════════════════════════════════════════
#   MAIN
# ══════════════════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser(description="NSE Auto Trading Bot")
    parser.add_argument("--live",    action="store_true", help="Enable LIVE trading (real orders)")
    parser.add_argument("--broker",  type=str, default="zerodha", help="zerodha | upstox | angel")
    parser.add_argument("--monitor", action="store_true", help="Monitor positions only (no new trades)")
    parser.add_argument("--summary", action="store_true", help="Print today's P&L and exit")
    args = parser.parse_args()

    # ── Safety warning for live mode ──────────────────────────────
    if args.live:
        print(Fore.RED + Style.BRIGHT + """
  ╔══════════════════════════════════════════════════════╗
  ║  ⚠️  WARNING: LIVE TRADING MODE ENABLED              ║
  ║  REAL MONEY WILL BE USED. TRADES CANNOT BE UNDONE.  ║
  ╚══════════════════════════════════════════════════════╝
        """ + Style.RESET_ALL)
        confirm = input("  Type 'YES I UNDERSTAND' to continue: ")
        if confirm.strip() != "YES I UNDERSTAND":
            print("  Aborted.")
            sys.exit(0)

    broker   = get_broker(live=args.live, broker_name=args.broker)
    executor = TradeExecutor(broker)

    mode = "PAPER" if not args.live else f"LIVE ({args.broker.upper()})"
    print(Fore.GREEN + f"\n  🤖 NSE AUTO TRADING BOT STARTED  |  Mode: {mode}\n" + Style.RESET_ALL)

    if args.summary:
        print_daily_summary()
        return

    if args.monitor:
        CONFIG["TRADE_START_TIME"] = "99:99"   # Disable new trades
        print(Fore.YELLOW + "  👁  MONITOR ONLY mode — no new trades\n" + Style.RESET_ALL)

    # ── Schedule scan every N minutes ─────────────────────────────
    interval = CONFIG["SCAN_INTERVAL_MIN"]
    schedule.every(interval).minutes.do(scan_and_trade, executor=executor)

    # ── Schedule EOD summary ──────────────────────────────────────
    schedule.every().day.at("15:30").do(print_daily_summary)

    # ── Run first scan immediately ────────────────────────────────
    scan_and_trade(executor)

    print(Fore.CYAN + f"  🕐 Auto-scanning every {interval} min. Press Ctrl+C to stop.\n" + Style.RESET_ALL)

    try:
        while True:
            schedule.run_pending()
            time.sleep(30)
    except KeyboardInterrupt:
        print(Fore.YELLOW + "\n  Bot stopped by user." + Style.RESET_ALL)
        executor.exit_all("MANUAL STOP")
        print_daily_summary()


if __name__ == "__main__":
    main()
