
import ccxt
import pandas as pd
import time
import json
import os
import logging
from datetime import datetime, timezone

# ==========================================
# VELISSE AI TRADING BOT
# ACTIVE PAPER TRADING - NO REAL ORDERS
# ==========================================

START_BALANCE = 20.00
FEE_RATE = 0.0026

SYMBOLS = ["BTC/EUR", "ETH/EUR"]

TIMEFRAME = "1m"
CHECK_INTERVAL = 60

MAX_POSITIONS = 2
POSITION_SIZE = 0.45

STOP_LOSS = 0.010
TAKE_PROFIT = 0.015
COOLDOWN_SECONDS = 300

STATE_FILE = "paper_state.json"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(message)s"
)

exchange = ccxt.kraken({
    "enableRateLimit": True
})

# ==========================================
# PAPER PORTFOLIO
# ==========================================

def new_state():
    return {
        "cash": START_BALANCE,
        "positions": {},
        "realized_pnl": 0.0,
        "last_trade": {},
        "last_candle": {},
        "trades": 0
    }


def load_state():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r") as f:
                state = json.load(f)
            logging.info("Bestaand paper portfolio geladen.")
            return state
        except Exception as e:
            logging.error(f"State laden mislukt: {e}")

    logging.info("Nieuw paper portfolio gestart.")
    return new_state()


state = load_state()


def save_state():
    temp_file = STATE_FILE + ".tmp"

    with open(temp_file, "w") as f:
        json.dump(state, f, indent=4)

    os.replace(temp_file, STATE_FILE)


# ==========================================
# INDICATORS
# ==========================================

def get_market_data(symbol):
    candles = exchange.fetch_ohlcv(
        symbol,
        timeframe=TIMEFRAME,
        limit=100
    )

    df = pd.DataFrame(
        candles,
        columns=[
            "timestamp", "open", "high",
            "low", "close", "volume"
        ]
    )

    # Gebruik alleen volledig gesloten candles
    df = df.iloc[:-1].copy()

    df["ema9"] = df["close"].ewm(
        span=9, adjust=False
    ).mean()

    df["ema21"] = df["close"].ewm(
        span=21, adjust=False
    ).mean()

    delta = df["close"].diff()

    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)

    avg_gain = gain.ewm(
        alpha=1/14, adjust=False
    ).mean()

    avg_loss = loss.ewm(
        alpha=1/14, adjust=False
    ).mean()

    rs = avg_gain / avg_loss.replace(0, 1e-10)

    df["rsi"] = 100 - (100 / (1 + rs))

    return df


# ==========================================
# PORTFOLIO
# ==========================================

def portfolio_value():
    total = state["cash"]

    for symbol, position in state["positions"].items():
        try:
            price = exchange.fetch_ticker(symbol)["last"]
            total += position["quantity"] * price
        except Exception:
            total += position["quantity"] * position["entry_price"]

    return total


def show_portfolio():
    value = portfolio_value()
    pnl = value - START_BALANCE
    percentage = (pnl / START_BALANCE) * 100

    logging.info(
        f"PORTFOLIO | Cash: €{state['cash']:.2f} | "
        f"Waarde: €{value:.2f} | "
        f"Winst/verlies: €{pnl:.2f} ({percentage:.2f}%) | "
        f"Transacties: {state['trades']}"
    )


# ==========================================
# BUY
# ==========================================

def paper_buy(symbol, price):
    if symbol in state["positions"]:
        return

    if len(state["positions"]) >= MAX_POSITIONS:
        return

    last_trade = state["last_trade"].get(symbol, 0)

    if time.time() - last_trade < COOLDOWN_SECONDS:
        return

    investment = state["cash"] * POSITION_SIZE

    if investment < 2:
        return

    fee = investment * FEE_RATE
    quantity = (investment - fee) / price

    state["cash"] -= investment

    state["positions"][symbol] = {
        "entry_price": price,
        "quantity": quantity,
        "cost": investment,
        "opened": datetime.now(timezone.utc).isoformat()
    }

    state["last_trade"][symbol] = time.time()
    state["trades"] += 1

    logging.info(
        f"PAPER BUY | {symbol} | "
        f"Prijs: €{price:.2f} | "
        f"Investering: €{investment:.2f}"
    )

    save_state()


# ==========================================
# SELL
# ==========================================

def paper_sell(symbol, price, reason):
    position = state["positions"].get(symbol)

    if not position:
        return

    quantity = position["quantity"]

    proceeds = quantity * price
    fee = proceeds * FEE_RATE
    net_proceeds = proceeds - fee

    pnl = net_proceeds - position["cost"]

    state["cash"] += net_proceeds
    state["realized_pnl"] += pnl

    del state["positions"][symbol]

    state["last_trade"][symbol] = time.time()
    state["trades"] += 1

    logging.info(
        f"PAPER SELL | {symbol} | "
        f"Prijs: €{price:.2f} | "
        f"Resultaat: €{pnl:.4f} | "
        f"Reden: {reason}"
    )

    save_state()


# ==========================================
# TRADING STRATEGY
# ==========================================

def analyze_symbol(symbol):
    df = get_market_data(symbol)

    if len(df) < 30:
        return

    current = df.iloc[-1]

    price = exchange.fetch_ticker(symbol)["last"]

    ema9 = current["ema9"]
    ema21 = current["ema21"]
    rsi = current["rsi"]

    if pd.isna(rsi):
        return

    logging.info(
        f"MARKET | {symbol} | "
        f"Prijs €{price:.2f} | "
        f"EMA9 {ema9:.2f} | "
        f"EMA21 {ema21:.2f} | "
        f"RSI {rsi:.1f}"
    )

    position = state["positions"].get(symbol)

    # Automatisch verkopen
    if position:
        entry = position["entry_price"]

        if price <= entry * (1 - STOP_LOSS):
            paper_sell(symbol, price, "STOP LOSS")
            return

        if price >= entry * (1 + TAKE_PROFIT):
            paper_sell(symbol, price, "TAKE PROFIT")
            return

        if ema9 < ema21 or rsi < 38:
            paper_sell(symbol, price, "BEARISH SIGNAL")
            return

    # Verwerk iedere gesloten candle slechts eenmaal
    candle_id = int(current["timestamp"])

    if state["last_candle"].get(symbol) == candle_id:
        return

    state["last_candle"][symbol] = candle_id
    save_state()

    # Actievere koopstrategie
    buy_signal = (
        ema9 > ema21
        and 48 <= rsi <= 68
        and current["close"] > ema9
    )

    if not position and buy_signal:
        paper_buy(symbol, price)


# ==========================================
# MAIN LOOP
# ==========================================

def main():
    logging.info("====================================")
    logging.info("VELISSE ACTIVE TRADING BOT STARTED")
    logging.info("MODE: PAPER TRADING")
    logging.info("REAL ORDERS: DISABLED")
    logging.info("MARKET CHECK: EVERY 60 SECONDS")
    logging.info("====================================")

    while True:
        try:
            for symbol in SYMBOLS:
                try:
                    analyze_symbol(symbol)
                except Exception as e:
                    logging.error(
                        f"Fout bij {symbol}: {e}"
                    )

                time.sleep(2)

            show_portfolio()
            save_state()

        except Exception as e:
            logging.error(f"Hoofdfout: {e}")

        time.sleep(CHECK_INTERVAL)


if __name__ == "__main__":
    main()
