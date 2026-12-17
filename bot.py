
# -*- coding: utf-8 -*-
"""
VELISSE AI TRADING BOT
Uitsluitend PAPER TRADING.
Geen echte koop- of verkooporders.
"""

import time
import logging
import ccxt
import pandas as pd

# INSTELLINGEN
STARTKAPITAAL = 20.00
HANDELSKOSTEN = 0.0026
MUNTEN = ["BTC/EUR", "ETH/EUR"]
CONTROLE_INTERVAL = 3600  # 1 uur

# PAPER PORTFOLIO
saldo = STARTKAPITAAL
posities = {}
gerealiseerde_winst = 0.0

# LOGGING
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(message)s"
)

# Alleen openbare marktgegevens ophalen.
exchange = ccxt.kraken({
    "enableRateLimit": True
})


def koop(munt, prijs):
    global saldo

    if munt in posities or saldo < 1:
        return

    bedrag = saldo / 2
    hoeveelheid = (bedrag * (1 - HANDELSKOSTEN)) / prijs

    saldo -= bedrag

    posities[munt] = {
        "hoeveelheid": hoeveelheid,
        "aankoopprijs": prijs,
        "inleg": bedrag
    }

    logging.info(
        "VIRTUEEL GEKOCHT: %s voor €%.2f",
        munt, bedrag
    )


def verkoop(munt, prijs):
    global saldo, gerealiseerde_winst

    if munt not in posities:
        return

    positie = posities.pop(munt)

    opbrengst = (
        positie["hoeveelheid"]
        * prijs
        * (1 - HANDELSKOSTEN)
    )

    winst = opbrengst - positie["inleg"]

    saldo += opbrengst
    gerealiseerde_winst += winst

    logging.info(
        "VIRTUEEL VERKOCHT: %s | Resultaat: €%.2f",
        munt, winst
    )


def analyseer_munt(munt):
    candles = exchange.fetch_ohlcv(
        munt,
        timeframe="1h",
        limit=250
    )

    df = pd.DataFrame(
        candles,
        columns=[
            "tijd", "open", "high",
            "low", "close", "volume"
        ]
    )

    if len(df) < 201:
        logging.warning("Onvoldoende gegevens voor %s", munt)
        return

    df["EMA50"] = df["close"].ewm(
        span=50, adjust=False
    ).mean()

    df["EMA200"] = df["close"].ewm(
        span=200, adjust=False
    ).mean()

    delta = df["close"].diff()

    winst = delta.clip(lower=0).rolling(14).mean()
    verlies = (-delta.clip(upper=0)).rolling(14).mean()

    rs = winst / verlies
    df["RSI"] = 100 - (100 / (1 + rs))

    # Laatste volledig gesloten candle
    laatste = df.iloc[-2]

    prijs = float(laatste["close"])
    ema50 = float(laatste["EMA50"])
    ema200 = float(laatste["EMA200"])
    rsi = float(laatste["RSI"])

    if pd.isna(rsi):
        logging.warning("RSI niet beschikbaar voor %s", munt)
        return

    if ema50 > ema200 and 40 <= rsi <= 65:
        signaal = "KOOP"

    elif ema50 < ema200 or rsi > 75:
        signaal = "VERKOOP"

    else:
        signaal = "GEEN HANDEL"

    logging.info(
        "%s | Prijs €%.2f | EMA50 %.2f | EMA200 %.2f | RSI %.2f | %s",
        munt, prijs, ema50, ema200, rsi, signaal
    )

    if signaal == "KOOP":
        koop(munt, prijs)

    elif signaal == "VERKOOP":
        verkoop(munt, prijs)


def toon_portfolio():
    logging.info("-----------------------------")
    logging.info("VELISSE PAPER PORTFOLIO")
    logging.info("Startkapitaal: €%.2f", STARTKAPITAAL)
    logging.info("Beschikbaar saldo: €%.2f", saldo)
    logging.info("Gerealiseerde winst: €%.2f", gerealiseerde_winst)
    logging.info("Open posities: %s", list(posities.keys()))
    logging.info("Echte handel: UIT")
    logging.info("-----------------------------")


def hoofdprogramma():
    logging.info("VELISSE AI TRADING BOT GESTART")
    logging.info("Modus: PAPER TRADING")
    logging.info("Echte transacties: UIT")

    while True:
        logging.info("Nieuwe controle gestart.")

        for munt in MUNTEN:
            try:
                analyseer_munt(munt)

            except Exception:
                logging.exception(
                    "Fout bij analyse van %s", munt
                )

        toon_portfolio()

        logging.info("Volgende controle over 1 uur.")

        time.sleep(CONTROLE_INTERVAL)


if __name__ == "__main__":
    hoofdprogramma()
