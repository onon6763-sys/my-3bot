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

SYMBOLS = [
    "ETH/USDT:USDT",
    "SOL/USDT:USDT",
    "XRP/USDT:USDT",
    "DOGE/USDT:USDT",
    "SUI/USDT:USDT",
    "BNB/USDT:USDT"
]

TRADE_USDT = 15.0
LEVERAGE = 5
GAP_THRESHOLD = 0.0005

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
    for sym in SYMBOLS:
        try:
            exchange.set_leverage(LEVERAGE, sym)
        except Exception:
            pass

def get_open_positions():
    positions = exchange.fetch_positions(SYMBOLS)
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

def open_pair(sym_1, side_1, sym_2, side_2):
    t1 = exchange.fetch_ticker(sym_1)
    t2 = exchange.fetch_ticker(sym_2)
    amt_1 = float(exchange.amount_to_precision(sym_1, TRADE_USDT / t1["last"]))
    amt_2 = float(exchange.amount_to_precision(sym_2, TRADE_USDT / t2["last"]))
    exchange.create_market_order(sym_1, side_1, amt_1)
    exchange.create_market_order(sym_2, side_2, amt_2)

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

def find_best_pair():
    changes = {}
    for sym in SYMBOLS:
        c = exchange.fetch_ohlcv(sym, timeframe="1m", limit=2)
        changes[sym] = (c[-1][4] - c[0][1]) / c[0][1]
    sorted_syms = sorted(changes.items(), key=lambda x: x[1])
    lowest_sym, lowest_chg = sorted_syms[0]
    highest_sym, highest_chg = sorted_syms[-1]
    return highest_sym, lowest_sym, (highest_chg - lowest_chg)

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
                high_sym, low_sym, gap = find_best_pair()
                safe, status_msg = check_can_trade(exchange, high_sym, low_sym)
                bot_state["status"] = status_msg
                if safe and gap > GAP_THRESHOLD:
                    open_pair(high_sym, "sell", low_sym, "buy")
        except Exception as e:
            bot_state["status"] = "ERR: " + str(e)[:45]
            time.sleep(4)
        time.sleep(2)

@app.route("/status")
def status():
    return jsonify(bot_state)

threading.Thread(target=trading_loop, daemon=True).start()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)
