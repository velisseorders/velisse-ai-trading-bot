
import ccxt
import pandas as pd
import time
import json
import os
import logging
import urllib.request
import urllib.parse
from datetime import datetime, timezone

# ==========================================
# VELISSE ACTIVE TRADING WORKER
# PAPER TRADING ONLY
# ==========================================

START_BALANCE = 20.00
FEE_RATE = 0.0026

SYMBOLS = ["BTC/EUR", "ETH/EUR"]

TIMEFRAME = "1m"
CHECK_INTERVAL = 60

POSITION_SIZE = 0.45
MAX_POSITIONS = 2

STOP_LOSS = 0.010
TAKE_PROFIT = 0.015

COOLDOWN = 300

STATE_FILE = os.getenv("STATE_FILE", "paper_state.json")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

exchange = ccxt.kraken({
    "enableRateLimit": True
})

# ==========================================
# PORTFOLIO
# ==========================================

def new_state():
    return {
        "cash": START_BALANCE,
        "positions": {},
        "realized_pnl": 0.0,
        "trades": 0,
        "last_trade": {},
        "last_candle": {},
        "profit_10_notified": False
    }


def load_state():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r") as f:
                saved_state = json.load(f)

            saved_state.setdefault("profit_10_notified", False)
            return saved_state

        except Exception as e:
            logging.error(f"State error: {e}")

    logging.info("Nieuw paper portfolio: €20")
    return new_state()


state = load_state()


def save_state():
    temp = STATE_FILE + ".tmp"

    with open(temp, "w") as f:
        json.dump(state, f, indent=4)

    os.replace(temp, STATE_FILE)


# ==========================================
# TELEGRAM NOTIFICATIONS
# ==========================================

def send_telegram(message):
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")

    if not token or not chat_id:
        logging.error("Telegram gegevens ontbreken in Render")
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"

    data = urllib.parse.urlencode({
        "chat_id": chat_id,
        "text": message
    }).encode()

    try:
        request = urllib.request.Request(url, data=data)

        with urllib.request.urlopen(request, timeout=10) as response:
            result = json.loads(response.read().decode())

        if result.get("ok"):
            logging.info("Telegram melding succesvol verstuurd")
            return True

        logging.error("Telegram API heeft de melding geweigerd")
        return False

    except Exception:
        logging.exception("Telegram melding mislukt")
        return False


# ==========================================
# INDICATORS
# ==========================================

def market_data(symbol):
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
# PAPER BUY
# ==========================================

def paper_buy(symbol, price):

    if symbol in state["positions"]:
        return

    if len(state["positions"]) >= MAX_POSITIONS:
        return

    last = state["last_trade"].get(symbol, 0)

    if time.time() - last < COOLDOWN:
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
        "opened": datetime.now(
            timezone.utc
        ).isoformat()
    }

    state["last_trade"][symbol] = time.time()
    state["trades"] += 1

    logging.info(
        f"PAPER BUY | {symbol} | "
        f"Prijs €{price:.2f} | "
        f"Bedrag €{investment:.2f}"
    )

    save_state()


# ==========================================
# PAPER SELL
# ==========================================

def paper_sell(symbol, price, reason):

    position = state["positions"].get(symbol)

    if not position:
        return

    proceeds = position["quantity"] * price
    fee = proceeds * FEE_RATE

    net = proceeds - fee
    pnl = net - position["cost"]

    state["cash"] += net
    state["realized_pnl"] += pnl

    del state["positions"][symbol]

    state["last_trade"][symbol] = time.time()
    state["trades"] += 1

    logging.info(
        f"PAPER SELL | {symbol} | "
        f"Resultaat €{pnl:.4f} | "
        f"Reden: {reason}"
    )

    save_state()


# ==========================================
# STRATEGY
# ==========================================

def analyze(symbol):

    df = market_data(symbol)

    if len(df) < 30:
        return

    current = df.iloc[-1]

    ticker = exchange.fetch_ticker(symbol)
    price = ticker["last"]

    if price is None:
        return

    ema9 = current["ema9"]
    ema21 = current["ema21"]
    rsi = current["rsi"]

    if pd.isna(rsi):
        return

    position = state["positions"].get(symbol)

    logging.info(
        f"MARKET | {symbol} | "
        f"Price €{price:.2f} | "
        f"EMA9 {ema9:.2f} | "
        f"EMA21 {ema21:.2f} | "
        f"RSI {rsi:.1f}"
    )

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

    candle = int(current["timestamp"])

    if state["last_candle"].get(symbol) == candle:
        return

    state["last_candle"][symbol] = candle
    save_state()

    buy_signal = (
        ema9 > ema21
        and 48 <= rsi <= 68
        and current["close"] > ema9
    )

    if not position and buy_signal:
        paper_buy(symbol, price)


# ==========================================
# PORTFOLIO REPORT + €10 ALERT
# ==========================================

def report():

    total = state["cash"]

    for symbol, position in state["positions"].items():

        ticker = exchange.fetch_ticker(symbol)
        price = ticker["last"]

        if price is None:
            raise ValueError(f"Geen marktprijs beschikbaar voor {symbol}")

        total += position["quantity"] * price

    pnl = total - START_BALANCE

    logging.info(
        f"PORTFOLIO | "
        f"Saldo €{state['cash']:.2f} | "
        f"Totale waarde €{total:.2f} | "
        f"P&L €{pnl:.4f} | "
        f"Transacties {state['trades']}"
    )

    if pnl >= 10 and not state["profit_10_notified"]:

        message = (
            "🎉 VÉLISSE TRADING ALERT!\n\n"
            "Je portfolio heeft €10 winst bereikt!\n"
            f"Totale winst: €{pnl:.2f}\n"
            f"Totale waarde: €{total:.2f}\n\n"
            "Dit is PAPER TRADING, geen echte winst."
        )

        if send_telegram(message):
            state["profit_10_notified"] = True
            save_state()


# ==========================================
# MAIN
# ==========================================

def main():

    logging.info("================================")
    logging.info("VELISSE ACTIVE WORKER STARTED")
    logging.info("MODE: PAPER TRADING")
    logging.info("REAL ORDERS: DISABLED")
    logging.info("MARKET CHECK: 60 SECONDS")
    logging.info("TELEGRAM ALERT: €10 PROFIT")
    logging.info("================================")

    while True:

        for symbol in SYMBOLS:

            try:
                analyze(symbol)

            except Exception:
                logging.exception(
                    f"Fout bij {symbol}"
                )

            time.sleep(2)

        try:
            report()
            save_state()

        except Exception:
            logging.exception("Portfolio error")

        time.sleep(CHECK_INTERVAL)


if __name__ == "__main__":
    main()
