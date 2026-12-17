
# -*- coding: utf-8 -*-
"""
VELISSE AI TRADING BOT
PAPER TRADING ONLY - NO REAL ORDERS
"""

import os
import time
import logging
import threading
from datetime import datetime, timezone

import ccxt
import pandas as pd
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

STARTKAPITAAL = 20.00
HANDELSKOSTEN = 0.0026
MUNTEN = ["BTC/EUR", "ETH/EUR"]
CONTROLE_INTERVAL = 3600

saldo = STARTKAPITAAL
posities = {}
gerealiseerde_winst = 0.0
marktgegevens = {}
laatste_controle = None
status_lock = threading.Lock()
bot_thread_gestart = False

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(message)s"
)

exchange = ccxt.kraken({"enableRateLimit": True})

app = FastAPI(title="VELISSE Paper Trading API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET"],
    allow_headers=["*"],
)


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

    logging.info("PAPER KOOP: %s voor €%.2f", munt, bedrag)


def verkoop(munt, prijs):
    global saldo, gerealiseerde_winst

    if munt not in posities:
        return

    positie = posities.pop(munt)
    opbrengst = positie["hoeveelheid"] * prijs * (1 - HANDELSKOSTEN)
    winst = opbrengst - positie["inleg"]

    saldo += opbrengst
    gerealiseerde_winst += winst

    logging.info("PAPER VERKOOP: %s | Resultaat €%.2f", munt, winst)


def analyseer_munt(munt):
    candles = exchange.fetch_ohlcv(munt, timeframe="1h", limit=250)

    df = pd.DataFrame(
        candles,
        columns=["tijd", "open", "high", "low", "close", "volume"]
    )

    if len(df) < 201:
        logging.warning("Onvoldoende gegevens voor %s", munt)
        return

    df["EMA50"] = df["close"].ewm(span=50, adjust=False).mean()
    df["EMA200"] = df["close"].ewm(span=200, adjust=False).mean()

    delta = df["close"].diff()
    winst = delta.clip(lower=0).rolling(14).mean()
    verlies = (-delta.clip(upper=0)).rolling(14).mean()
    rs = winst / verlies
    df["RSI"] = 100 - (100 / (1 + rs))

    laatste = df.iloc[-2]

    prijs = float(laatste["close"])
    ema50 = float(laatste["EMA50"])
    ema200 = float(laatste["EMA200"])
    rsi = float(laatste["RSI"])

    if pd.isna(rsi):
        return

    if ema50 > ema200 and 40 <= rsi <= 65:
        signaal = "KOOP"
    elif ema50 < ema200 or rsi > 75:
        signaal = "VERKOOP"
    else:
        signaal = "GEEN HANDEL"

    with status_lock:
        marktgegevens[munt] = {
            "prijs": prijs,
            "ema50": ema50,
            "ema200": ema200,
            "rsi": rsi,
            "signaal": signaal
        }

        if signaal == "KOOP":
            koop(munt, prijs)
        elif signaal == "VERKOOP":
            verkoop(munt, prijs)

    logging.info(
        "%s | €%.2f | RSI %.2f | %s",
        munt, prijs, rsi, signaal
    )


def portfolio_status():
    with status_lock:
        posities_data = {}
        marktwaarde = 0.0

        for munt, positie in posities.items():
            prijs = marktgegevens.get(munt, {}).get(
                "prijs", positie["aankoopprijs"]
            )
            waarde = positie["hoeveelheid"] * prijs
            marktwaarde += waarde

            posities_data[munt] = {
                **positie,
                "huidige_prijs": prijs,
                "waarde": waarde,
                "ongerealiseerde_winst": waarde - positie["inleg"]
            }

        return {
            "bot": "VELISSE AI TRADING BOT",
            "modus": "PAPER TRADING",
            "echte_transacties": False,
            "startkapitaal": STARTKAPITAAL,
            "saldo": saldo,
            "gerealiseerde_winst": gerealiseerde_winst,
            "open_posities": posities_data,
            "marktgegevens": dict(marktgegevens),
            "totale_portfoliowaarde": saldo + marktwaarde,
            "laatste_controle": laatste_controle
        }


def hoofdprogramma():
    global laatste_controle

    logging.info("VELISSE BOT GESTART - PAPER TRADING")
    logging.info("ECHTE TRANSACTIES: UIT")

    while True:
        logging.info("Nieuwe controle gestart.")

        for munt in MUNTEN:
            try:
                analyseer_munt(munt)
            except Exception:
                logging.exception("Fout bij analyse van %s", munt)

        with status_lock:
            laatste_controle = datetime.now(timezone.utc).isoformat()

        logging.info("Portfolio: %s", portfolio_status())
        time.sleep(CONTROLE_INTERVAL)


@app.on_event("startup")
def start_bot():
    global bot_thread_gestart

    if not bot_thread_gestart:
        thread = threading.Thread(target=hoofdprogramma, daemon=True)
        thread.start()
        bot_thread_gestart = True


@app.get("/")
def home():
    return {
        "status": "online",
        "bot": "VELISSE",
        "modus": "PAPER TRADING",
        "echte_transacties": False
    }


@app.get("/api/status")
def api_status():
    return portfolio_status()
