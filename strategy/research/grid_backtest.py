"""Grid bot backtest: replays the RealGridBot tick on hourly bars.

Research only, not investment advice. Read-only: reads a local CSV of public
bars (``data.py --fetch``), places no orders and needs no credentials.

What it mirrors from ``strategy/app/real_grid_bot.py`` (RealGridBot._tick):

* daily loss limit (``daily_pnl < -max_daily_loss_usd``; the live bot compares
  this THB P&L with the "usd" number as is, and so does this replay)
* flash-crash breaker (> 5 % drop since the last tick)
* stale and aged order cancels (``stale_threshold_pct``, placed distance x1.25,
  4 h maximum age)
* ATR-percentile regime (100 bars, ATR 14): low_vol / normal / high_vol /
  extreme, with the same parameter changes; extreme halts the symbol
* BUY re-grid when the regime changes
* SMA10/SMA30 bear filter: cancels BUYs and skips the rest of the tick
* stop-loss SELL at the tick price when a lot is ``stop_loss_pct`` under its
  buy, with the 1 % chase
* fixed or ATR spacing, the fee floor (0.5 %), grid levels, the 0.7 % exit
  when no BUY is open, max open orders, buy_only, auto-compounding
* lots: a SELL takes the highest lot under its price first, then the oldest;
  0.1 % fee per side on each side's own notional

What it simplifies (read the report with these in mind):

* one tick per bar close instead of every 60 s; a resting order fills inside
  the next bar when its limit is touched (low <= BUY, high >= SELL), at the
  limit price, never better; a lot bought in a bar is not sold in that bar
* the flash-crash check sees hourly closes, not 60 s prices
* one symbol at a time: the portfolio-wide notional cap and the capital
  allocation across symbols are not modelled
* prices are Binance global USDT bars times a constant THB rate (``--fx``);
  the grid works in percent, so this changes the THB size of a trade, not
  the shape of the result
* SELLs need base the grid itself holds (the live bot checks the exchange
  balance, which can include coins the grid did not buy)

Halts: ``as_live`` keeps a halt for good, as the live bot does until someone
re-enables it. ``resume`` lifts it (next tick for a flash crash, next day for
the daily loss, the first non-extreme regime for extreme) to judge the grid's
economics without operator action.
"""

from __future__ import annotations

import argparse
import itertools
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field

from data import load_csv
from futures_backtest import Bar
from significance import t_test_mean

FEE_PCT = 0.1  # Binance TH, per side
MIN_PROFITABLE_SPACING_PCT = 0.5
MAX_GRID_LEVELS = 10
MAX_ORDER_AGE_BARS = 4  # 4 h at 1 h bars
STOP_LOSS_CHASE_PCT = 1.0
FLASH_CRASH_PCT = 5.0
CAPITAL_BASE_THB = 3000.0
BARS_PER_DAY = 24
WINDOW_BARS = 30 * BARS_PER_DAY


@dataclass
class GridConfig:
    symbol: str
    grid_spacing_pct: float = 1.5
    grid_levels: int = 3
    order_size: float = 0.00005
    max_daily_loss_usd: float = 50.0
    max_open_orders: int = 10
    stale_threshold_pct: float = 5.0
    volatility_mode: str = "fixed"
    atr_period: int = 14
    atr_multiplier: float = 1.5
    min_spacing_pct: float = 0.5
    max_spacing_pct: float = 5.0
    auto_compound_enabled: bool = True
    compound_threshold_thb: float = 500.0
    compound_factor: float = 0.1
    max_compound_multiplier: float = 3.0
    buy_only: bool = False
    stop_loss_pct: float = 3.0


# SYMBOL_DEFAULTS of real_grid_bot.py for the pairs Binance global also lists.
# Fields left out keep the RealGridConfig class defaults, as in the live bot.
PRESETS: dict[str, dict] = {
    "BTC": dict(
        grid_spacing_pct=3.0,
        grid_levels=1,
        order_size=0.00005,
        max_daily_loss_usd=50.0,
        max_open_orders=1,
        volatility_mode="fixed",
        buy_only=True,
        stale_threshold_pct=15.0,
    ),
    "ETH": dict(
        grid_spacing_pct=2.0,
        grid_levels=2,
        order_size=0.002,
        max_daily_loss_usd=50.0,
        volatility_mode="atr",
        stale_threshold_pct=2.5,
    ),
    "BNB": dict(
        grid_spacing_pct=2.0,
        grid_levels=1,
        order_size=0.01,
        max_daily_loss_usd=40.0,
        volatility_mode="fixed",
        stale_threshold_pct=2.5,
    ),
    "SOL": dict(
        grid_spacing_pct=3.0,
        grid_levels=2,
        order_size=0.05,
        max_daily_loss_usd=30.0,
        volatility_mode="atr",
        stale_threshold_pct=3.5,
    ),
    "XRP": dict(
        grid_spacing_pct=2.0,
        grid_levels=1,
        order_size=3.0,
        max_daily_loss_usd=25.0,
        volatility_mode="fixed",
        stale_threshold_pct=2.5,
    ),
}

REGIME_KEYS = ("grid_levels", "grid_spacing_pct", "min_spacing_pct", "stale_threshold_pct")
# The live bot's fallbacks for an untouched class default (_regime_base_for).
REGIME_FALLBACKS = {"grid_levels": 2, "grid_spacing_pct": 1.5, "min_spacing_pct": 1.0}


def regime_base(cfg: GridConfig, preset: dict) -> dict:
    base = {}
    for key in REGIME_KEYS:
        if key in preset or key not in REGIME_FALLBACKS:
            base[key] = getattr(cfg, key)
        else:
            base[key] = REGIME_FALLBACKS[key]
    return base


def true_ranges(bars: Sequence[Bar]) -> list[float]:
    return [max(b.high - b.low, abs(b.high - p.close), abs(b.low - p.close)) for p, b in itertools.pairwise(bars)]


def atr_percentile(window: Sequence[Bar], period: int) -> float | None:
    """_detect_regime: percentile of the latest ATR among the window's ATRs."""
    trs = true_ranges(window)
    if len(window) < 30 or len(trs) < period:
        return None
    atrs = [sum(trs[i - period : i]) / period for i in range(period, len(trs) + 1)]
    current = atrs[-1]
    return sum(1 for v in atrs if v < current) / len(atrs) * 100.0


def classify(pct: float) -> str:
    if pct >= 90:
        return "extreme"
    if pct >= 75:
        return "high_vol"
    if pct < 25:
        return "low_vol"
    return "normal"


def trend_of(closes: Sequence[float]) -> str:
    if len(closes) < 30:
        return "neutral"
    sma10 = sum(closes[-10:]) / 10
    sma30 = sum(closes[-30:]) / 30
    diff = (sma10 - sma30) / sma30 * 100
    return "bullish" if diff > 0.5 else "bearish" if diff < -0.5 else "neutral"


@dataclass
class Order:
    side: str
    price: float
    qty: float
    placed_bar: int
    extent_pct: float
    stop_lot: float | None = None  # buy price of the lot this stop protects


@dataclass
class SimState:
    lots: dict[float, list[float]] = field(default_factory=dict)  # buy price -> [qty, fill bar]
    buys: dict[float, Order] = field(default_factory=dict)
    sells: dict[float, Order] = field(default_factory=dict)
    stop_placed: dict[float, float] = field(default_factory=dict)  # lot -> stop limit price
    regime: str = "normal"
    halted: str | None = None
    halted_day: int = -1
    last_price: float = 0.0
    daily_pnl: float = 0.0
    cumulative_pnl: float = 0.0
    fees: float = 0.0
    trades: int = 0
    wins: int = 0
    stop_exits: int = 0
    halts: list[dict] = field(default_factory=list)
    bars_halted: int = 0
    bars_bear: int = 0
    bars_extreme: int = 0


def held_qty(st: SimState) -> float:
    return sum(q for q, _ in st.lots.values())


def reserved_qty(st: SimState) -> float:
    return sum(o.qty for o in st.sells.values())


def order_size(cfg: GridConfig, st: SimState) -> float:
    if not cfg.auto_compound_enabled or st.cumulative_pnl <= 0:
        return cfg.order_size
    hits = int(st.cumulative_pnl / cfg.compound_threshold_thb)
    if hits <= 0:
        return cfg.order_size
    return cfg.order_size * min(1.0 + hits * cfg.compound_factor, cfg.max_compound_multiplier)


def lot_order(st: SimState, sell: Order) -> list[float]:
    first = sell.stop_lot if sell.stop_lot in st.lots else None
    if first is None:
        below = [p for p in st.lots if p < sell.price]
        first = max(below) if below else None
    rest = sorted((p for p in st.lots if p != first), key=lambda p: st.lots[p][1])
    return ([first] if first is not None else []) + rest


def fill_sell(st: SimState, sell: Order, journal: list, bar_index: int) -> None:
    fee_rate = FEE_PCT / 100.0
    remaining = sell.qty
    gross = fee = 0.0
    for lot in lot_order(st, sell):
        if remaining <= 1e-12:
            break
        qty = st.lots[lot][0]
        take = min(qty, remaining)
        gross += (sell.price - lot) * take
        fee += (lot * take + sell.price * take) * fee_rate
        remaining -= take
        if qty - take <= 1e-12:
            del st.lots[lot]
            st.stop_placed.pop(lot, None)
        else:
            st.lots[lot][0] = qty - take
            if lot == sell.stop_lot:
                st.stop_placed.pop(lot, None)
    net = gross - fee
    st.daily_pnl += net
    st.cumulative_pnl += net
    st.fees += fee
    st.trades += 1
    st.wins += 1 if net > 0 else 0
    st.stop_exits += 1 if sell.stop_lot is not None else 0
    journal.append({"bar": bar_index, "net": net, "stop": sell.stop_lot is not None})


def halt(st: SimState, reason: str, bar: Bar, day: int) -> None:
    if st.halted is None:
        st.halts.append({"time_ms": bar.open_time_ms, "reason": reason})
    st.halted = reason
    st.halted_day = day


def run(bars: Sequence[Bar], cfg: GridConfig, preset: dict, fx: float, mode: str) -> dict:
    """Replay the grid over bars (prices already in THB). mode: as_live | resume."""
    st = SimState()
    base = regime_base(cfg, preset)
    journal: list = []
    equity: list[float] = []  # realized + mark-to-market of open lots, per bar
    exposure_peak = 0.0
    warmup = 100
    for i in range(warmup, len(bars)):
        bar = bars[i]
        day = (i - warmup) // BARS_PER_DAY

        # 1. Orders that rested during this bar.
        for price in sorted(st.buys, reverse=True):
            if bar.low <= price:
                o = st.buys.pop(price)
                if price in st.lots:
                    st.lots[price][0] += o.qty
                else:
                    st.lots[price] = [o.qty, i]
        for price in sorted(st.sells):
            o = st.sells[price]
            if bar.high >= price and o.placed_bar < i:
                del st.sells[price]
                fill_sell(st, o, journal, i)

        price = bar.close
        mtm = sum((price - lot) * q for lot, (q, _) in st.lots.items())
        equity.append(st.cumulative_pnl + mtm)
        exposure_peak = max(exposure_peak, sum(lot * q for lot, (q, _) in st.lots.items()))

        # 2. The tick at the bar close.
        if (i - warmup) % BARS_PER_DAY == 0 and i > warmup:
            st.daily_pnl = 0.0
            if mode == "resume" and st.halted == "daily_loss":
                st.halted = None
        if st.daily_pnl < -cfg.max_daily_loss_usd:
            halt(st, "daily_loss", bar, day)
        if st.halted and mode == "resume" and st.halted == "flash_crash":
            st.halted = None
        if st.halted and not (mode == "resume" and st.halted == "extreme"):
            st.bars_halted += 1
            st.buys.clear()  # a halt cancels nothing live, but a halted grid places no new BUY
            continue
        if st.last_price > 0 and (st.last_price - price) / st.last_price * 100 > FLASH_CRASH_PCT:
            halt(st, "flash_crash", bar, day)
            st.last_price = price
            st.bars_halted += 1
            continue
        st.last_price = price

        # Stale / aged cancels.
        for book, side in ((st.buys, "BUY"), (st.sells, "SELL")):
            for p, o in list(book.items()):
                pct = max(cfg.stale_threshold_pct, o.extent_pct * 1.25) / 100.0
                drift = p < price * (1 - pct) if side == "BUY" else p > price * (1 + pct)
                if drift or i - o.placed_bar >= MAX_ORDER_AGE_BARS:
                    del book[p]
                    if o.stop_lot is not None:
                        st.stop_placed.pop(o.stop_lot, None)

        # Regime.
        prev = st.regime
        pct = atr_percentile(bars[i - 99 : i + 1], cfg.atr_period)
        regime = classify(pct) if pct is not None else st.regime
        st.regime = regime
        if regime == "extreme":
            st.bars_extreme += 1
            halt(st, "extreme", bar, day)
            st.bars_halted += 1
            continue
        if st.halted == "extreme":  # resume mode: the regime left extreme
            st.halted = None
        floor = max(MIN_PROFITABLE_SPACING_PCT, base["min_spacing_pct"])
        if regime == "low_vol":
            cfg.grid_levels = max(base["grid_levels"], min(base["grid_levels"] + 1, MAX_GRID_LEVELS))
            cfg.grid_spacing_pct = max(1.0, base["grid_spacing_pct"] * 0.67)
            cfg.min_spacing_pct = max(MIN_PROFITABLE_SPACING_PCT, base["min_spacing_pct"] * 0.8)
            cfg.stale_threshold_pct = base["stale_threshold_pct"]
        elif regime == "high_vol":
            cfg.grid_levels = max(base["grid_levels"] - 1, 1)
            cfg.grid_spacing_pct = base["grid_spacing_pct"] * 1.5
            cfg.min_spacing_pct = max(MIN_PROFITABLE_SPACING_PCT, min(floor * 1.5, cfg.max_spacing_pct))
            cfg.stale_threshold_pct = base["stale_threshold_pct"] * 1.5
        else:
            for key in REGIME_KEYS:
                setattr(cfg, key, base[key])
        if prev != regime or len(st.buys) > cfg.grid_levels:
            st.buys.clear()

        # Bear filter: cancel BUYs and skip the rest of the tick (stop-loss included).
        if trend_of([b.close for b in bars[i - 34 : i + 1]]) == "bearish":
            st.bars_bear += 1
            st.buys.clear()
            continue

        # Stop-loss.
        if not cfg.buy_only:
            for lot in list(st.lots):
                placed = st.stop_placed.get(lot)
                if placed is not None:
                    if placed not in st.sells:
                        continue
                    if price < placed * (1 - STOP_LOSS_CHASE_PCT / 100.0):
                        del st.sells[placed]
                        del st.stop_placed[lot]
                    else:
                        continue
                if (lot - price) / lot >= cfg.stop_loss_pct / 100.0:
                    qty = st.lots[lot][0]
                    if price in st.sells or qty > held_qty(st) - reserved_qty(st) + 1e-12:
                        continue
                    st.sells[price] = Order("SELL", price, qty, i, 0.0, stop_lot=lot)
                    st.stop_placed[lot] = price

        # Spacing.
        if cfg.volatility_mode == "atr":
            trs = true_ranges(bars[i - cfg.atr_period : i + 1])
            atr_pct = sum(trs[-cfg.atr_period :]) / cfg.atr_period / price * 100 * cfg.atr_multiplier
            mult = 1.5 if regime == "high_vol" else 1.0
            spacing_pct = max(cfg.min_spacing_pct, min(cfg.max_spacing_pct, atr_pct * mult))
        else:
            spacing_pct = cfg.grid_spacing_pct
        spacing_pct = max(spacing_pct, MIN_PROFITABLE_SPACING_PCT, cfg.min_spacing_pct)
        spacing = price * spacing_pct / 100.0

        # Levels.
        size = order_size(cfg, st)
        for level in range(1, cfg.grid_levels + 1):
            if len(st.buys) + len(st.sells) >= cfg.max_open_orders:
                break
            buy_price = price - spacing * level
            if buy_price not in st.buys and len(st.buys) < cfg.grid_levels:
                st.buys[buy_price] = Order("BUY", buy_price, size, i, (price - buy_price) / price * 100)
            if cfg.buy_only:
                continue
            sell_price = price * 1.007 if not st.buys and len(st.sells) <= 1 else price + spacing * level
            free = held_qty(st) - reserved_qty(st)
            if sell_price not in st.sells and free + 1e-12 >= size:
                st.sells[sell_price] = Order("SELL", sell_price, size, i, (sell_price - price) / price * 100)

    final_price = bars[-1].close
    unrealized = sum((final_price - lot) * q for lot, (q, _) in st.lots.items())
    held_value = sum(final_price * q for q, _ in st.lots.values())
    return {
        "mode": mode,
        "realized_thb": st.cumulative_pnl,
        "unrealized_thb": unrealized,
        "total_thb": st.cumulative_pnl + unrealized,
        "fees_thb": st.fees,
        "round_trips": st.trades,
        "win_rate": st.wins / st.trades if st.trades else None,
        "stop_loss_exits": st.stop_exits,
        "open_lots_at_end": len(st.lots),
        "held_value_at_end_thb": held_value,
        "peak_inventory_cost_thb": exposure_peak,
        "halts": st.halts,
        "share_halted": st.bars_halted / max(1, len(bars) - warmup),
        "share_bear_paused": st.bars_bear / max(1, len(bars) - warmup),
        "share_extreme": st.bars_extreme / max(1, len(bars) - warmup),
        "max_drawdown_thb": max_drawdown(equity),
        "window_pnl_thb": window_pnl(equity),
        "_equity": equity,
    }


def max_drawdown(equity: Sequence[float]) -> float:
    peak, worst = 0.0, 0.0
    for e in equity:
        peak = max(peak, e)
        worst = max(worst, peak - e)
    return worst


def window_pnl(equity: Sequence[float]) -> list[float]:
    """P&L of each 30-day window (equity change), realized plus open lots."""
    out, start = [], 0.0
    for end in range(WINDOW_BARS - 1, len(equity), WINDOW_BARS):
        out.append(equity[end] - start)
        start = equity[end]
    return out


def buy_and_hold(bars: Sequence[Bar], warmup: int, notional: float) -> dict:
    """Buy notional THB at the first tick's close, sell at the end; fee both sides."""
    entry, exit_ = bars[warmup].close, bars[-1].close
    qty = notional / entry
    fee = (notional + qty * exit_) * FEE_PCT / 100.0
    return {"notional_thb": notional, "total_thb": qty * (exit_ - entry) - fee}


def verdict(res: dict, hold: dict) -> dict:
    windows = res["window_pnl_thb"]
    returns = [w / CAPITAL_BASE_THB for w in windows]
    test = t_test_mean(returns) if len(returns) >= 3 else {"p_value": None}
    reasons = []
    if res["total_thb"] <= 0:
        reasons.append("loses money over the period")
    if res["total_thb"] <= hold["total_thb"]:
        reasons.append("does not beat buy-and-hold of the same capital")
    p = test.get("p_value")
    if p is None or p >= 0.05:
        reasons.append("30-day results are not significantly above zero (p >= 0.05)")
    if res["max_drawdown_thb"] > 0.25 * CAPITAL_BASE_THB:
        reasons.append("drawdown above 25% of the 3,000 THB capital base")
    if res["share_halted"] > 0.5:
        reasons.append("halted more than half the time")
    return {"pass": not reasons, "reasons": reasons, "t_test": test}


def fmt(x: float | None, d: int = 0) -> str:
    return "n/a" if x is None else f"{x:,.{d}f}"


def report(rows: list[dict], meta: dict) -> str:
    lines = [
        f"# Grid bot backtest, {meta['start']} to {meta['end']} (1h bars)",
        "",
        "Research only, not investment advice. Read-only: public Binance spot bars, no credentials, no orders.",
        f"Settings: SYMBOL_DEFAULTS of real_grid_bot.py, prices x {meta['fx']} THB/USDT, "
        f"fee {FEE_PCT}% per side, capital base {CAPITAL_BASE_THB:,.0f} THB per symbol.",
        "",
        "| Symbol | Mode | Total THB | Realized | Open lots | Fees | Round trips | Win rate | Stops | "
        "Max DD THB | Peak inventory THB | Halted | Bear-paused | B&H same capital | p (30d) | Gate |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for r in rows:
        res, hold, v = r["result"], r["hold"], r["verdict"]
        p = v["t_test"].get("p_value")
        wr = res["win_rate"]
        lines.append(
            f"| {r['symbol']} | {res['mode']} | {fmt(res['total_thb'])} | {fmt(res['realized_thb'])} | "
            f"{fmt(res['unrealized_thb'])} | {fmt(res['fees_thb'])} | {res['round_trips']} | "
            f"{'n/a' if wr is None else f'{wr:.0%}'} | {res['stop_loss_exits']} | {fmt(res['max_drawdown_thb'])} | "
            f"{fmt(res['peak_inventory_cost_thb'])} | {res['share_halted']:.0%} | {res['share_bear_paused']:.0%} | "
            f"{fmt(hold['total_thb'])} | {fmt(p, 2)} | {'PASS' if v['pass'] else 'FAIL'} |"
        )
    lines += ["", "## First halt per symbol (as_live)", ""]
    for r in rows:
        if r["result"]["mode"] != "as_live":
            continue
        halts = r["result"]["halts"]
        first = halts[0] if halts else None
        when = "never" if not first else f"{first['reason']} at bar time {first['time_ms']}"
        lines.append(f"- {r['symbol']}: {when}")
    lines += ["", "## Gate failures", ""]
    for r in rows:
        if not r["verdict"]["pass"]:
            lines.append(f"- {r['symbol']} ({r['result']['mode']}): " + "; ".join(r["verdict"]["reasons"]))
    lines += [
        "",
        "Columns: Total = realized + open lots marked at the last close. B&H same capital = buying, at the first "
        "tick, the peak inventory cost the grid reached and holding to the end. p = one-sample t-test of 30-day "
        "P&L / capital base. See the module docstring for what the replay simplifies.",
    ]
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Replay the RealGridBot on hourly bars (research only).")
    ap.add_argument("--csv", action="append", required=True, help="SYMBOL=path, e.g. ETH=/tmp/ETHUSDT_1h.csv")
    ap.add_argument("--fx", type=float, default=33.0, help="THB per USDT (constant)")
    ap.add_argument("--out", help="Markdown report path")
    ap.add_argument("--json", help="JSON report path")
    args = ap.parse_args(argv)

    rows, starts, ends = [], [], []
    for spec in args.csv:
        sym, _, path = spec.partition("=")
        sym = sym.upper()
        if sym not in PRESETS:
            ap.error(f"no preset for {sym}; known: {', '.join(PRESETS)}")
        bars = [
            Bar(b.open_time_ms, b.open * args.fx, b.high * args.fx, b.low * args.fx, b.close * args.fx, b.volume)
            for b in load_csv(path)
        ]
        if len(bars) < 200:
            ap.error(f"{sym}: too few bars ({len(bars)})")
        starts.append(bars[0].open_time_ms)
        ends.append(bars[-1].open_time_ms)
        for mode in ("as_live", "resume"):
            preset = PRESETS[sym]
            cfg = GridConfig(symbol=sym + "THB", **preset)
            res = run(bars, cfg, preset, args.fx, mode)
            hold = buy_and_hold(bars, 100, max(res["peak_inventory_cost_thb"], 1.0))
            rows.append({"symbol": sym, "result": res, "hold": hold, "verdict": verdict(res, hold)})

    import datetime as _dt

    def day(ms):
        return _dt.datetime.fromtimestamp(ms / 1000, _dt.UTC).strftime("%Y-%m-%d")

    meta = {"start": day(min(starts)), "end": day(max(ends)), "fx": args.fx}
    text = report(rows, meta)
    if args.out:
        with open(args.out, "w") as fh:
            fh.write(text)
    else:
        sys.stdout.write(text)
    if args.json:
        for r in rows:
            r["result"].pop("_equity", None)
        with open(args.json, "w") as fh:
            json.dump({"meta": meta, "rows": rows}, fh, indent=2, default=str)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
