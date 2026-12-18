import os
import time
import threading
import ccxt
from flask import Flask, jsonify
from flask_cors import CORS
from safety import check_can_trade, check_equity_guard

API_KEY = os.environ.get("API_KEY")
API_SECRET = os.environ.get("API_SECRET")
TESTNET = os.environ.get("TESTNET", "true").lower() == "true"

SYMBOL_1 = "BTC/USDT:USDT"
SYMBOL_2 = "ETH/USDT:USDT"
TRADE_USDT = 20.0
LEVERAGE = 5
GAP_THRESHOLD = 0.0003

app = Flask(__name__)
CORS(app)

bot_state = {
    "status": "Starting",
    "balance": 0.0,
    "pnl": 0.0,
    "active_trades": [],
    "history": []
}

exchange = ccxt.bybit({
    "apiKey": API_KEY,
    "secret": API_SECRET,
    "enableRateLimit": True,
    "options": {"defaultType": "swap"},
})

if TESTNET:
    exchange.set_sandbox_mode(True)

def setup():
    for sym in [SYMBOL_1, SYMBOL_2]:
        try:
            exchange.set_leverage(LEVERAGE, sym)
        except Exception:
            pass

def get_open_positions():
    positions = exchange.fetch_positions([SYMBOL_1, SYMBOL_2])
    active = []
    for p in positions:
        contracts = float(p.get("contracts") or 0)
        if contracts > 0:
            active.append(p)
    return active

def close_all(positions):
    for p in positions:
        sym = p["symbol"]
        side = "sell" if p["side"] == "long" else "buy"
        amt = float(p["contracts"])
        exchange.create_market_order(sym, side, amt, params={"reduceOnly": True})

def open_pair(side_1, side_2):
    t1 = exchange.fetch_ticker(SYMBOL_1)
    t2 = exchange.fetch_ticker(SYMBOL_2)
    amt_1 = float(exchange.amount_to_precision(SYMBOL_1, TRADE_USDT / t1["last"]))
    amt_2 = float(exchange.amount_to_precision(SYMBOL_2, TRADE_USDT / t2["last"]))
    exchange.create_market_order(SYMBOL_1, side_1, amt_1)
    exchange.create_market_order(SYMBOL_2, side_2, amt_2)

def update_dashboard_data(active):
    try:
        bal = exchange.fetch_balance()
        bot_state["balance"] = round(float(bal["USDT"]["total"]), 2)
    except Exception:
        pass
    trades_list = []
    for p in active:
        trades_list.append({
            "symbol": p["symbol"],
            "side": p["side"],
            "size": p["contracts"],
            "pnl": round(float(p.get("unrealizedPnl") or 0), 3)
        })
    bot_state["active_trades"] = trades_list
    try:
        closed = exchange.fetch_closed_pnl(limit=20)
        hist = []
        for c in closed:
            hist.append({
                "symbol": c.get("symbol"),
                "side": c.get("side"),
                "pnl": round(float(c.get("closedPnl") or 0), 3),
                "time": c.get("datetime")
            })
        bot_state["history"] = hist
    except Exception:
        pass

def trading_loop():
    setup()
    while True:
        try:
            active = get_open_positions()
            update_dashboard_data(active)
            if len(active) > 0:
                total_pnl = sum(float(p.get("unrealizedPnl") or 0) for p in active)
                bot_state["pnl"] = round(total_pnl, 3)
                bot_state["status"] = "In Trade"
                action = check_equity_guard(total_pnl)
                if action == "PROFIT":
                    close_all(active)
                    bot_state["status"] = "Profit Taken"
                    time.sleep(2)
                elif action == "LOSS":
                    close_all(active)
                    bot_state["status"] = "Max Loss Pause"
                    time.sleep(600)
            else:
                bot_state["pnl"] = 0.0
                safe, status_msg = check_can_trade(exchange, SYMBOL_1, SYMBOL_2)
                bot_state["status"] = status_msg
                if safe:
                    c1 = exchange.fetch_ohlcv(SYMBOL_1, timeframe="1m", limit=2)
                    c2 = exchange.fetch_ohlcv(SYMBOL_2, timeframe="1m", limit=2)
                    chg1 = (c1[-1][4] - c1[0][1]) / c1[0][1]
                    chg2 = (c2[-1][4] - c2[0][1]) / c2[0][1]
                    diff = chg1 - chg2
                    if diff > GAP_THRESHOLD:
                        open_pair("sell", "buy")
                    elif diff < -GAP_THRESHOLD:
                        open_pair("buy", "sell")
        except Exception:
            bot_state["status"] = "Reconnecting"
            time.sleep(3)
        time.sleep(1)

@app.route("/")
def index():
    return jsonify({"service": "my-3bot", "ok": True, "state": bot_state})

@app.route("/status")
def status():
    return jsonify(bot_state)

threading.Thread(target=trading_loop, daemon=True).start()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)
