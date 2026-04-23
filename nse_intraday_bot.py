"""
╔══════════════════════════════════════════════════════════════════╗
║          NSE INTRADAY TRADING BOT — Python Script               ║
║          Buy Today → Sell Today (Intraday Only)                  ║
║  Indicators: EMA, RSI, MACD, VWAP, Volume, Breakout             ║
╚══════════════════════════════════════════════════════════════════╝

SETUP (Run once):
    pip install yfinance pandas numpy ta colorama tabulate schedule

USAGE:
    python nse_intraday_bot.py                  # Scan all stocks
    python nse_intraday_bot.py --auto           # Auto scan every 15 min
    python nse_intraday_bot.py --stock RELIANCE # Single stock analysis
    python nse_intraday_bot.py --log            # Save results to CSV
"""

import argparse
import os
import sys
import time
import csv
import json
from datetime import datetime, date
from typing import Optional

# ─── INSTALL CHECK ────────────────────────────────────────────────
required = ["yfinance", "pandas", "numpy", "ta", "colorama", "tabulate", "schedule"]
missing = []
for pkg in required:
    try:
        __import__(pkg)
    except ImportError:
        missing.append(pkg)

if missing:
    print(f"\n❌ Missing packages: {', '.join(missing)}")
    print(f"   Run: pip install {' '.join(missing)}\n")
    sys.exit(1)

import yfinance as yf
import pandas as pd
import numpy as np
import ta
import schedule
from colorama import Fore, Back, Style, init
from tabulate import tabulate

init(autoreset=True)

# ══════════════════════════════════════════════════════════════════
#  CONFIGURATION — EDIT HERE
# ══════════════════════════════════════════════════════════════════

CONFIG = {
    # ── Stock Universe ──────────────────────────────────────────
    "NIFTY_50": [
        "RELIANCE", "TCS", "HDFCBANK", "INFY", "ICICIBANK",
        "HINDUNILVR", "ITC", "SBIN", "BHARTIARTL", "KOTAKBANK",
        "LT", "AXISBANK", "ASIANPAINT", "MARUTI", "SUNPHARMA",
        "TITAN", "WIPRO", "ULTRACEMCO", "NESTLEIND", "BAJFINANCE",
        "TECHM", "POWERGRID", "NTPC", "ONGC", "JSWSTEEL",
        "TATASTEEL", "TATAMOTORS", "M&M", "ADANIENT", "ADANIPORTS",
        "BAJAJFINSV", "COALINDIA", "HCLTECH", "DRREDDY", "CIPLA",
        "DIVISLAB", "GRASIM", "EICHERMOT", "HEROMOTOCO", "HINDALCO",
        "INDUSINDBK", "APOLLOHOSP", "BRITANNIA", "TATACONSUM", "UPL",
        "BPCL", "SHREECEM", "VEDL", "HAVELLS", "PIDILITIND"
    ],

    "NIFTY_NEXT_50": [
        "BEL", "HAL", "DIXON", "ZOMATO", "NYKAA",
        "PAYTM", "DELHIVERY", "LTF", "IRCTC", "RECLTD",
        "PFC", "SIEMENS", "ABB", "BOSCHLTD", "MCDOWELL-N",
        "GODREJCP", "DABUR", "MARICO", "COLPAL", "PGHH",
        "BANKBARODA", "CANBK", "PNB", "IOB", "FEDERALBNK",
        "IDFCFIRSTB", "BANDHANBNK", "RBLBANK", "LICHSGFIN", "IBULHSGFIN",
        "GAIL", "IOC", "HPCL", "MGL", "IGL",
        "CONCOR", "NMDC", "SAIL", "JINDALSTEL", "NATIONALUM",
        "PERSISTENT", "MPHASIS", "LTIM", "COFORGE", "KPITTECH",
        "ASTRAL", "POLYCAB", "TATACOMM", "MAXHEALTH", "FORTIS"
    ],

    # ── Analysis Settings ───────────────────────────────────────
    "INTERVAL": "5m",           # Candle interval: 1m, 5m, 15m
    "PERIOD": "1d",             # Data period: 1d for today
    "SCAN_LIST": "NIFTY_50",    # Which list to scan: NIFTY_50 / NIFTY_NEXT_50 / ALL

    # ── Entry Filters ────────────────────────────────────────────
    "RSI_MIN": 52,              # RSI must be above this
    "RSI_MAX": 70,              # RSI must be below this (not overbought)
    "MIN_VOLUME_MULTIPLIER": 1.5,  # Current volume must be > 1.5x average
    "MIN_PRICE": 50,            # Minimum stock price (₹)
    "MAX_PRICE": 10000,         # Maximum stock price (₹)
    "RISK_REWARD_MIN": 2.0,     # Minimum R:R ratio

    # ── Risk Settings ────────────────────────────────────────────
    "CAPITAL": 100000,          # Your capital (₹)
    "RISK_PER_TRADE_PCT": 1.5,  # Max risk per trade (% of capital)
    "SL_ATR_MULTIPLIER": 1.2,   # Stop loss = Entry - (1.2 × ATR)

    # ── Output ───────────────────────────────────────────────────
    "SAVE_LOG": True,           # Save results to CSV
    "LOG_FILE": "intraday_log.csv",
    "SHOW_TOP": 10,             # Show top N signals
}

# ══════════════════════════════════════════════════════════════════
#  UTILITY FUNCTIONS
# ══════════════════════════════════════════════════════════════════

def clear():
    os.system("cls" if os.name == "nt" else "clear")

def banner():
    now = datetime.now().strftime("%d %b %Y  %H:%M:%S")
    print(Fore.GREEN + "╔" + "═" * 66 + "╗")
    print(Fore.GREEN + "║" + Fore.YELLOW + "  📈 NSE INTRADAY BOT  ─  BUY & SELL SAME DAY  ".center(66) + Fore.GREEN + "║")
    print(Fore.GREEN + "║" + Fore.CYAN + f"  🕐 {now}  ─  Scanning {CONFIG['SCAN_LIST']}".center(66) + Fore.GREEN + "║")
    print(Fore.GREEN + "╚" + "═" * 66 + "╝" + Style.RESET_ALL)
    print()

def ticker_nse(symbol: str) -> str:
    """Add .NS suffix for NSE stocks in yfinance"""
    return symbol.strip() + ".NS"

def color_signal(signal: str) -> str:
    if signal == "🟢 BUY":
        return Fore.GREEN + Style.BRIGHT + signal + Style.RESET_ALL
    elif signal == "🔴 SKIP":
        return Fore.RED + signal + Style.RESET_ALL
    return Fore.YELLOW + signal + Style.RESET_ALL

def color_risk(risk: str) -> str:
    mapping = {"LOW": Fore.GREEN, "MEDIUM": Fore.YELLOW, "HIGH": Fore.RED}
    return mapping.get(risk.upper(), "") + risk + Style.RESET_ALL

# ══════════════════════════════════════════════════════════════════
#  DATA FETCHER
# ══════════════════════════════════════════════════════════════════

def fetch_data(symbol: str) -> Optional[pd.DataFrame]:
    """Fetch intraday OHLCV data from Yahoo Finance"""
    ticker = ticker_nse(symbol)
    try:
        df = yf.download(
            ticker,
            period=CONFIG["PERIOD"],
            interval=CONFIG["INTERVAL"],
            progress=False,
            auto_adjust=True,
        )
        if df.empty or len(df) < 20:
            return None

        df.columns = [c[0] if isinstance(c, tuple) else c for c in df.columns]
        df.columns = [c.lower() for c in df.columns]
        df.dropna(inplace=True)
        return df

    except Exception:
        return None

# ══════════════════════════════════════════════════════════════════
#  TECHNICAL INDICATORS
# ══════════════════════════════════════════════════════════════════

def compute_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """Calculate all technical indicators"""
    close = df["close"]
    high  = df["high"]
    low   = df["low"]
    vol   = df["volume"]

    # ── Moving Averages ──────────────────────────────────────────
    df["ema9"]  = ta.trend.ema_indicator(close, window=9)
    df["ema20"] = ta.trend.ema_indicator(close, window=20)
    df["ema50"] = ta.trend.ema_indicator(close, window=min(50, len(df)-1))

    # ── RSI ──────────────────────────────────────────────────────
    df["rsi"] = ta.momentum.rsi(close, window=14)

    # ── MACD ─────────────────────────────────────────────────────
    macd = ta.trend.MACD(close, window_slow=26, window_fast=12, window_sign=9)
    df["macd"]        = macd.macd()
    df["macd_signal"] = macd.macd_signal()
    df["macd_hist"]   = macd.macd_diff()

    # ── VWAP ─────────────────────────────────────────────────────
    df["vwap"] = (close * vol).cumsum() / vol.cumsum()

    # ── Bollinger Bands ──────────────────────────────────────────
    bb = ta.volatility.BollingerBands(close, window=20, window_dev=2)
    df["bb_upper"] = bb.bollinger_hband()
    df["bb_lower"] = bb.bollinger_lband()
    df["bb_mid"]   = bb.bollinger_mavg()

    # ── ATR (Volatility) ─────────────────────────────────────────
    df["atr"] = ta.volatility.average_true_range(high, low, close, window=14)

    # ── Volume Analysis ──────────────────────────────────────────
    df["vol_avg"]    = vol.rolling(window=20).mean()
    df["vol_ratio"]  = vol / df["vol_avg"]

    # ── Supertrend (manual) ──────────────────────────────────────
    atr = df["atr"]
    hl2 = (high + low) / 2
    df["st_upper"] = hl2 + (3 * atr)
    df["st_lower"] = hl2 - (3 * atr)

    return df

# ══════════════════════════════════════════════════════════════════
#  SIGNAL GENERATOR
# ══════════════════════════════════════════════════════════════════

def analyze_stock(symbol: str) -> Optional[dict]:
    """Full analysis pipeline for one stock"""

    df = fetch_data(symbol)
    if df is None:
        return None

    df = compute_indicators(df)

    # ── Latest values ────────────────────────────────────────────
    last       = df.iloc[-1]
    prev       = df.iloc[-2]
    close      = last["close"]
    high_today = df["high"].max()
    low_today  = df["low"].min()

    rsi        = last["rsi"]
    macd       = last["macd"]
    macd_sig   = last["macd_signal"]
    macd_hist  = last["macd_hist"]
    vwap       = last["vwap"]
    ema9       = last["ema9"]
    ema20      = last["ema20"]
    ema50      = last["ema50"]
    atr        = last["atr"]
    vol_ratio  = last["vol_ratio"]
    bb_upper   = last["bb_upper"]
    bb_lower   = last["bb_lower"]

    # ── Filters ──────────────────────────────────────────────────
    if not (CONFIG["MIN_PRICE"] <= close <= CONFIG["MAX_PRICE"]):
        return None
    if pd.isna(rsi) or pd.isna(ema50):
        return None

    # ── Scoring System (0–10) ────────────────────────────────────
    score   = 0
    reasons = []

    # 1. Trend: Price above EMAs
    above_ema20 = close > ema20
    above_ema50 = close > ema50
    ema_uptrend = ema9 > ema20 > ema50

    if above_ema50:
        score += 1
        reasons.append("✅ Above 50 EMA (uptrend)")
    if above_ema20:
        score += 1
    if ema_uptrend:
        score += 1
        reasons.append("✅ EMA9 > EMA20 > EMA50 (bullish stack)")

    # 2. RSI in sweet spot
    if CONFIG["RSI_MIN"] <= rsi <= CONFIG["RSI_MAX"]:
        score += 2
        reasons.append(f"✅ RSI {rsi:.1f} in buy zone (52–70)")
    elif rsi > 70:
        score -= 2
        reasons.append(f"⚠️ RSI {rsi:.1f} overbought")

    # 3. MACD bullish crossover
    macd_cross = macd > macd_sig and prev["macd"] <= prev["macd_signal"]
    macd_above = macd > macd_sig and macd_hist > 0
    if macd_cross:
        score += 2
        reasons.append("✅ MACD bullish crossover signal")
    elif macd_above:
        score += 1
        reasons.append("✅ MACD above signal line")

    # 4. VWAP: Price above VWAP
    if close > vwap:
        score += 1
        reasons.append(f"✅ Price ₹{close:.1f} above VWAP ₹{vwap:.1f}")

    # 5. Volume surge
    if vol_ratio >= CONFIG["MIN_VOLUME_MULTIPLIER"]:
        score += 2
        reasons.append(f"✅ Volume {vol_ratio:.1f}x avg (strong demand)")

    # 6. Breakout detection (price near resistance breakout)
    resistance = df["high"].rolling(20).max().iloc[-2]
    if close > resistance * 0.995:
        score += 1
        reasons.append(f"✅ Breakout above ₹{resistance:.1f} resistance")

    # 7. Not range-bound (BB squeeze check)
    bb_width = (bb_upper - bb_lower) / last["bb_mid"] if last["bb_mid"] != 0 else 0
    if bb_width < 0.02:
        score -= 1
        reasons.append("⚠️ Bollinger Band squeeze — sideways market")

    # ── Entry / SL / Target Calculation ──────────────────────────
    entry = close
    sl    = round(entry - (CONFIG["SL_ATR_MULTIPLIER"] * atr), 2)
    risk  = entry - sl

    target1 = round(entry + (2.0 * risk), 2)  # 1:2 R:R
    target2 = round(entry + (3.0 * risk), 2)  # 1:3 R:R

    rr_ratio = round((target1 - entry) / risk, 2) if risk > 0 else 0

    # Risk per trade
    max_risk_amt = CONFIG["CAPITAL"] * CONFIG["RISK_PER_TRADE_PCT"] / 100
    qty          = max(1, int(max_risk_amt / risk)) if risk > 0 else 0
    invest_amt   = round(qty * entry, 2)

    # ── Risk Classification ───────────────────────────────────────
    if score >= 8:
        risk_level = "LOW"
    elif score >= 6:
        risk_level = "MEDIUM"
    else:
        risk_level = "HIGH"

    # ── Final Signal ─────────────────────────────────────────────
    signal = "🟢 BUY" if (
        score >= 6 and
        above_ema50 and
        CONFIG["RSI_MIN"] <= rsi <= CONFIG["RSI_MAX"] and
        close > vwap and
        vol_ratio >= 1.3 and
        rr_ratio >= CONFIG["RISK_REWARD_MIN"]
    ) else "🔴 SKIP"

    return {
        "symbol":     symbol,
        "signal":     signal,
        "score":      score,
        "close":      round(close, 2),
        "entry":      entry,
        "sl":         sl,
        "sl_pct":     round((entry - sl) / entry * 100, 2),
        "target1":    target1,
        "t1_pct":     round((target1 - entry) / entry * 100, 2),
        "target2":    target2,
        "t2_pct":     round((target2 - entry) / entry * 100, 2),
        "rr":         rr_ratio,
        "rsi":        round(rsi, 1),
        "macd_cross": "YES" if macd_cross else "No",
        "vwap":       round(vwap, 2),
        "vol_ratio":  round(vol_ratio, 2),
        "risk_level": risk_level,
        "qty":        qty,
        "invest":     invest_amt,
        "reasons":    reasons,
        "day_high":   round(high_today, 2),
        "day_low":    round(low_today, 2),
    }

# ══════════════════════════════════════════════════════════════════
#  DISPLAY RESULTS
# ══════════════════════════════════════════════════════════════════

def print_trade_card(r: dict):
    """Print detailed trade card for a BUY signal"""
    print(Fore.GREEN + "┌" + "─" * 64 + "┐")
    print(Fore.GREEN + f"│  📌 {r['symbol']:<20}  Score: {r['score']}/10   {color_risk(r['risk_level'])} RISK".ljust(70) + Fore.GREEN + "│")
    print(Fore.GREEN + "├" + "─" * 64 + "┤")
    print(Fore.GREEN + "│" + Style.RESET_ALL)

    # Price summary row
    print(f"   💰 CMP     : {Fore.CYAN}₹{r['close']}{Style.RESET_ALL}   "
          f"Day H: {Fore.GREEN}₹{r['day_high']}{Style.RESET_ALL}   "
          f"Day L: {Fore.RED}₹{r['day_low']}{Style.RESET_ALL}")
    print()

    # Trade plan
    print(f"   🎯 ENTRY   : {Fore.YELLOW}₹{r['entry']}{Style.RESET_ALL}")
    print(f"   🛑 STOP LOS: {Fore.RED}₹{r['sl']}{Style.RESET_ALL}  ({r['sl_pct']}% below)")
    print(f"   🎯 TARGET 1: {Fore.GREEN}₹{r['target1']}{Style.RESET_ALL}  (+{r['t1_pct']}%)")
    print(f"   🎯 TARGET 2: {Fore.GREEN}₹{r['target2']}{Style.RESET_ALL}  (+{r['t2_pct']}%)")
    print(f"   ⚖️  R:R      : 1:{r['rr']}")
    print()

    # Indicators
    print(f"   📊 RSI     : {Fore.CYAN}{r['rsi']}{Style.RESET_ALL}   "
          f"MACD Cross: {Fore.GREEN if r['macd_cross']=='YES' else Fore.WHITE}{r['macd_cross']}{Style.RESET_ALL}   "
          f"Vol Ratio: {Fore.YELLOW}{r['vol_ratio']}x{Style.RESET_ALL}")
    print(f"   📏 VWAP    : ₹{r['vwap']}")
    print()

    # Position sizing
    print(f"   💼 QTY     : {Fore.YELLOW}{r['qty']} shares{Style.RESET_ALL}   "
          f"Invest: {Fore.CYAN}₹{r['invest']:,.0f}{Style.RESET_ALL}")
    print()

    # Reasons
    print("   📝 Signals :")
    for reason in r["reasons"][:4]:
        print(f"      {reason}")
    print()

    # Intraday exit note
    print(f"   ⏰ EXIT RULE: {Fore.MAGENTA}SELL before 3:15 PM (INTRADAY ONLY){Style.RESET_ALL}")
    print(Fore.GREEN + "└" + "─" * 64 + "┘")
    print()

def print_summary_table(results: list):
    """Print compact summary table of all signals"""
    buy_signals = [r for r in results if r["signal"] == "🟢 BUY"]
    all_signals = sorted(results, key=lambda x: x["score"], reverse=True)

    print(Fore.YELLOW + Style.BRIGHT + f"\n  📊 SUMMARY — {len(buy_signals)} BUY Signals Found\n" + Style.RESET_ALL)

    headers = ["#", "STOCK", "SIGNAL", "SCORE", "CMP(₹)", "ENTRY(₹)", "SL(₹)", "T1(₹)", "T2(₹)", "R:R", "RSI", "VOL", "RISK"]
    rows = []

    for i, r in enumerate(all_signals[:CONFIG["SHOW_TOP"]], 1):
        rows.append([
            i,
            r["symbol"],
            r["signal"],
            f"{r['score']}/10",
            r["close"],
            r["entry"],
            r["sl"],
            r["target1"],
            r["target2"],
            f"1:{r['rr']}",
            r["rsi"],
            f"{r['vol_ratio']}x",
            r["risk_level"],
        ])

    print(tabulate(rows, headers=headers, tablefmt="rounded_outline"))
    print()

# ══════════════════════════════════════════════════════════════════
#  CSV LOGGER
# ══════════════════════════════════════════════════════════════════

def save_to_csv(results: list):
    """Save all BUY signals to CSV log"""
    buy_signals = [r for r in results if r["signal"] == "🟢 BUY"]
    if not buy_signals:
        return

    today = date.today().isoformat()
    now   = datetime.now().strftime("%H:%M:%S")

    fieldnames = [
        "date", "time", "symbol", "score", "entry", "sl", "sl_pct",
        "target1", "t1_pct", "target2", "t2_pct", "rr",
        "rsi", "vol_ratio", "risk_level", "qty", "invest"
    ]

    file_exists = os.path.isfile(CONFIG["LOG_FILE"])

    with open(CONFIG["LOG_FILE"], "a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        if not file_exists:
            writer.writeheader()
        for r in buy_signals:
            writer.writerow({
                "date": today, "time": now,
                **{k: r[k] for k in fieldnames if k not in ("date", "time")}
            })

    print(Fore.GREEN + f"  ✅ Results saved → {CONFIG['LOG_FILE']}" + Style.RESET_ALL)

# ══════════════════════════════════════════════════════════════════
#  SELL SIGNAL MONITOR
# ══════════════════════════════════════════════════════════════════

def check_exit(symbol: str, entry: float, sl: float, t1: float, t2: float):
    """Monitor open position for exit signals"""
    df = fetch_data(symbol)
    if df is None:
        print(f"  ⚠️  Cannot fetch {symbol}")
        return

    df = compute_indicators(df)
    last  = df.iloc[-1]
    close = last["close"]
    rsi   = last["rsi"]
    macd  = last["macd"]
    sig   = last["macd_signal"]

    print(Fore.CYAN + f"\n  📡 EXIT CHECK — {symbol}  CMP: ₹{close:.2f}" + Style.RESET_ALL)

    if close >= t2:
        print(Fore.GREEN + Style.BRIGHT + f"  🎉 TARGET 2 HIT! ₹{close:.2f} ≥ ₹{t2}  → SELL NOW" + Style.RESET_ALL)
    elif close >= t1:
        print(Fore.GREEN + f"  ✅ TARGET 1 HIT! ₹{close:.2f} ≥ ₹{t1}  → Consider partial sell" + Style.RESET_ALL)
    elif close <= sl:
        print(Fore.RED + Style.BRIGHT + f"  🛑 STOP LOSS HIT! ₹{close:.2f} ≤ ₹{sl}  → EXIT IMMEDIATELY" + Style.RESET_ALL)
    elif rsi > 72:
        print(Fore.YELLOW + f"  ⚠️  RSI {rsi:.1f} overbought — consider booking profits" + Style.RESET_ALL)
    elif macd < sig:
        print(Fore.YELLOW + f"  ⚠️  MACD bearish crossover — watch closely" + Style.RESET_ALL)
    else:
        gain_pct = round((close - entry) / entry * 100, 2)
        print(Fore.WHITE + f"  📈 Position active. CMP ₹{close:.2f}  |  P&L: {'+' if gain_pct>=0 else ''}{gain_pct}%  |  HOLD" + Style.RESET_ALL)

    # Force exit before market close
    now = datetime.now().strftime("%H:%M")
    if now >= "15:10":
        print(Fore.MAGENTA + Style.BRIGHT + f"  ⏰ 3:10 PM ALERT — Close all positions NOW (Intraday)" + Style.RESET_ALL)

# ══════════════════════════════════════════════════════════════════
#  MAIN SCANNER
# ══════════════════════════════════════════════════════════════════

def run_scan(single_stock: str = None):
    """Main scan function"""
    clear()
    banner()

    # Determine stock list
    if single_stock:
        symbols = [single_stock.upper()]
        print(Fore.CYAN + f"  🔍 Single stock mode: {single_stock}\n" + Style.RESET_ALL)
    else:
        if CONFIG["SCAN_LIST"] == "ALL":
            symbols = CONFIG["NIFTY_50"] + CONFIG["NIFTY_NEXT_50"]
        else:
            symbols = CONFIG[CONFIG["SCAN_LIST"]]
        print(Fore.CYAN + f"  🔍 Scanning {len(symbols)} stocks from {CONFIG['SCAN_LIST']}...\n" + Style.RESET_ALL)

    results = []
    buy_count = 0

    for i, sym in enumerate(symbols, 1):
        sys.stdout.write(f"\r  [{i:>3}/{len(symbols)}] Analyzing {sym:<15}  ✅ {buy_count} BUY signals found...")
        sys.stdout.flush()

        result = analyze_stock(sym)
        if result:
            results.append(result)
            if result["signal"] == "🟢 BUY":
                buy_count += 1

    print(f"\r  ✅ Scan complete! {len(results)} stocks analyzed.{' ' * 30}\n")

    if not results:
        print(Fore.RED + "  ❌ No data fetched. Check internet connection or market hours.\n" + Style.RESET_ALL)
        return

    # Sort by score
    results.sort(key=lambda x: x["score"], reverse=True)

    # Print summary table
    print_summary_table(results)

    # Print detailed cards for BUY signals
    buy_results = [r for r in results if r["signal"] == "🟢 BUY"]

    if buy_results:
        print(Fore.GREEN + Style.BRIGHT + f"\n  🎯 DETAILED TRADE SETUPS ({len(buy_results)} signals)\n" + Style.RESET_ALL)
        for r in buy_results:
            print_trade_card(r)
    else:
        print(Fore.RED + "  ❌ No strong BUY signals today. Market may be bearish or sideways.\n" + Style.RESET_ALL)
        print(Fore.YELLOW + "  💡 Tips:\n"
              "     • Wait for market to stabilize above VWAP\n"
              "     • Look for sector rotation clues\n"
              "     • Consider lower RSI threshold in config\n" + Style.RESET_ALL)

    # Intraday rules reminder
    print(Fore.CYAN + "─" * 68)
    print(f"  📋 INTRADAY RULES (Capital: ₹{CONFIG['CAPITAL']:,})")
    print("─" * 68 + Style.RESET_ALL)
    print("  ✅ Buy between 9:30 AM – 1:00 PM only")
    print("  ✅ Exit ALL positions before 3:15 PM")
    print("  ✅ If target not hit by 2:30 PM → exit at market price")
    print("  ❌ Never carry intraday position to next day")
    print("  ❌ Max 3 simultaneous intraday trades")
    print(Fore.RED + "\n  ⚠️  DISCLAIMER: For educational use only. Not SEBI registered advice.")
    print("     Always verify prices live on NSE/Zerodha before trading." + Style.RESET_ALL)
    print()

    # Save log
    if CONFIG["SAVE_LOG"]:
        save_to_csv(results)

    return results

# ══════════════════════════════════════════════════════════════════
#  AUTO SCHEDULER
# ══════════════════════════════════════════════════════════════════

def auto_scan():
    """Run scans automatically every 15 minutes during market hours"""
    now = datetime.now()
    hour = now.hour
    minute = now.minute

    # Only scan during NSE market hours: 9:15 AM – 3:15 PM
    if (hour == 9 and minute >= 15) or (10 <= hour <= 14) or (hour == 15 and minute <= 15):
        print(Fore.YELLOW + f"\n  🔄 Auto scan triggered at {now.strftime('%H:%M:%S')}" + Style.RESET_ALL)
        run_scan()
    else:
        print(Fore.YELLOW + f"  💤 Market closed. Next scan at 9:15 AM. Current time: {now.strftime('%H:%M')}" + Style.RESET_ALL)

# ══════════════════════════════════════════════════════════════════
#  ENTRY POINT
# ══════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="NSE Intraday Trading Bot")
    parser.add_argument("--auto",   action="store_true", help="Auto scan every 15 min during market hours")
    parser.add_argument("--stock",  type=str,            help="Analyze single stock (e.g., --stock RELIANCE)")
    parser.add_argument("--exit",   type=str,            help="Monitor exit for a position: SYMBOL,ENTRY,SL,T1,T2")
    parser.add_argument("--list",   type=str,            help="Override scan list: NIFTY_50 / NIFTY_NEXT_50 / ALL")
    parser.add_argument("--cap",    type=float,          help="Override capital (e.g., --cap 50000)")
    parser.add_argument("--log",    action="store_true", help="Force save results to CSV")
    args = parser.parse_args()

    # Apply overrides
    if args.list:
        CONFIG["SCAN_LIST"] = args.list.upper()
    if args.cap:
        CONFIG["CAPITAL"] = args.cap
    if args.log:
        CONFIG["SAVE_LOG"] = True

    # Exit monitor mode
    if args.exit:
        parts = args.exit.split(",")
        if len(parts) == 5:
            sym, entry, sl, t1, t2 = parts
            check_exit(sym.upper(), float(entry), float(sl), float(t1), float(t2))
        else:
            print("Usage: --exit SYMBOL,ENTRY,SL,TARGET1,TARGET2")
        sys.exit(0)

    # Single stock mode
    if args.stock:
        run_scan(single_stock=args.stock)
        sys.exit(0)

    # Auto mode
    if args.auto:
        print(Fore.GREEN + "\n  🤖 AUTO MODE: Scanning every 15 minutes during market hours..." + Style.RESET_ALL)
        run_scan()  # Run once immediately
        schedule.every(15).minutes.do(auto_scan)
        while True:
            schedule.run_pending()
            time.sleep(60)

    # Default: single scan
    else:
        run_scan()
