import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

HISTORY = {}
LAST_TRADE_SEQ = -100


def remember(state):
    for symbol in state.symbols:
        price = state.close(symbol)
        if price:
            series = HISTORY.setdefault(symbol, [])
            series.append(price)
            if len(series) > 240:
                del series[:-240]


def ema(values, span):
    if not values:
        return 0.0
    alpha = 2.0 / (span + 1.0)
    acc = float(values[0])
    for v in values[1:]:
        acc = alpha * v + (1.0 - alpha) * acc
    return acc


def score_symbol(series):
    if len(series) < 30:
        return -999.0
    now = series[-1]
    day_ago = series[-25] if len(series) >= 25 else series[0]
    week_ago = series[-121] if len(series) >= 121 else series[0]
    fast = ema(series[-48:], 9)
    slow = ema(series[-96:], 30)
    trend = (fast - slow) / slow if slow else 0.0
    momentum_day = now / day_ago - 1.0 if day_ago else 0.0
    momentum_week = now / week_ago - 1.0 if week_ago else 0.0
    # Volatility penalty: prefer steady climbs over one-bar spikes.
    moves = []
    tail = series[-25:]
    for a, b in zip(tail, tail[1:]):
        if a:
            moves.append(abs(b / a - 1.0))
    chop = sum(moves) / len(moves) if moves else 0.0
    return 2.2 * trend + 1.4 * momentum_day + 0.7 * momentum_week - 1.1 * chop


def on_batch(state, batch):
    global LAST_TRADE_SEQ
    remember(state)
    if state.warming_up:
        return []
    # Rebalance at most every six hourly bars to keep fees and impact low.
    if state.seq - LAST_TRADE_SEQ < 6:
        return []
    ranked = []
    for symbol, series in HISTORY.items():
        s = score_symbol(series)
        ranked.append((s, symbol))
    ranked.sort(reverse=True)
    winners = [sym for s, sym in ranked[:3] if s > 0.0035]
    orders = []
    # Exit anything that fell out of the winner set.
    for symbol, holding in list(state.positions.items()):
        if symbol not in winners and holding.qty > 0:
            orders.append({
                "side": "sell",
                "symbol": symbol,
                "qty": holding.qty,
                "max_slippage_bps": 250,
            })
    if winners and state.cash > 0:
        # Keep a cash buffer; split the rest across winners by rank.
        budget = state.cash * 92 // 100
        weights = [0.46, 0.32, 0.22][:len(winners)]
        total_w = sum(weights)
        for symbol, w in zip(winners, weights):
            want = int(budget * w / total_w)
            room = state.weight_room(symbol)
            amount = min(want, room)
            impact = state.impact_bps(symbol, amount) if amount > 0 else None
            if amount > 0 and (impact is None or impact < 180):
                orders.append({
                    "side": "buy",
                    "symbol": symbol,
                    "notional_quote_units": amount,
                    "max_slippage_bps": 250,
                })
    if orders:
        LAST_TRADE_SEQ = state.seq
    return orders[: state.hello["caps"]["max_orders_per_bar"]]


if __name__ == "__main__":
    makefun_bars.run(on_batch)
