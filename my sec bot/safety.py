MAX_SPREAD_PCT = 0.0015
ATR_MULTIPLIER = 2.0
PROFIT_TARGET = 0.08
MAX_LOSS = -2.00

def is_spread_safe(exchange, symbol):
    ob = exchange.fetch_order_book(symbol, limit=5)
    bid = ob["bids"][0][0]
    ask = ob["asks"][0][0]
    return ((ask - bid) / bid) <= MAX_SPREAD_PCT

def is_market_calm(exchange, symbol):
    ohlcv = exchange.fetch_ohlcv(symbol, timeframe="1m", limit=15)
    trs = []
    for i in range(1, len(ohlcv)):
        high = ohlcv[i][2]
        low = ohlcv[i][3]
        prev_close = ohlcv[i - 1][4]
        tr = max(high - low, abs(high - prev_close), abs(low - prev_close))
        trs.append(tr)
    avg_atr = sum(trs[:-1]) / len(trs[:-1])
    return trs[-1] <= (avg_atr * ATR_MULTIPLIER)

def check_can_trade(exchange, sym1, sym2):
    if not (is_spread_safe(exchange, sym1) and is_spread_safe(exchange, sym2)):
        return False, "Paused - High Spread"
    if not (is_market_calm(exchange, sym1) and is_market_calm(exchange, sym2)):
        return False, "Paused - High Volatility"
    return True, "Scanning Market"

def check_equity_guard(total_pnl):
    if total_pnl >= PROFIT_TARGET:
        return "PROFIT"
    if total_pnl <= MAX_LOSS:
        return "LOSS"
    return "HOLD"
