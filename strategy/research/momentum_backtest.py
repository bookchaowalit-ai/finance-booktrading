"""Trend-following (time-series momentum) backtest on daily spot bars.

Research only, not investment advice. Read-only: local CSVs of public bars
(``data.py --fetch --interval 1d --market spot``), no credentials, no orders.

Question: does a simple, long-only trend filter on a basket of large coins
beat holding the same basket, after costs, in both halves of the sample?

Design (fixed before looking at results, so nothing is fitted):

* Universe: every pair given; a coin joins once it has 200 days of history
  (the longest look-back), for the strategy and the benchmark alike.
* Calendar: every calendar day from the first bar to the last; a coin's
  missing day carries its last close forward, so a move across a gap lands
  on the day the coin trades again.
* Variants: hold a coin when its close is above its 50 / 100 / 200-day simple
  average (``sma50``, ``sma100``, ``sma200``), or when its 90 / 180-day return
  is positive (``tsmom90``, ``tsmom180``). Out of the market = cash (0 %).
  Overlays: ``ens`` holds the share of the 20/50/100/200-day averages the
  close is above; ``_vt`` scales a coin's slot down to a 50 % annual
  volatility (30-day realized, never above the slot); ``hold_vt`` is the
  held basket with only that scaling.
* Timing: the signal is read at a day's close and traded at the close
  ``--lag`` days later (default 1), so the bar that makes the signal never
  pays it; the position earns from the day after the trade.
* Weights: each available coin gets 1/N of the book, reset at every trade.
  Held weights drift with prices between trades.
* Costs: every trade pays ``--cost-bps`` (default 15 bps = 0.1 % Binance TH
  fee + 5 bps slippage) on the traded fraction, measured against the
  drifted weights, so rebalancing the benchmark costs too.
* Benchmark: the same basket held at 1/N all the time (``hold``), and BTC alone.
* Statistics: Sharpe on daily returns (365 days a year); the deflated Sharpe
  across the five variants; the autocorrelation-adjusted t-test of the daily
  return difference against ``hold``.

Gate (PASS needs all): positive CAGR; Sharpe above ``hold`` in both halves;
max drawdown below ``hold``'s; deflated-Sharpe probability >= 0.95.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import sys
from collections.abc import Sequence

from data import load_csv
from significance import autocorr_adjusted_t_test, deflated_sharpe, per_period_sharpe

DAYS_PER_YEAR = 365
WARMUP = 200  # longest look-back
# The first five were tested on 2026-12-21; the overlays were added the same
# day, fixed before their results were seen. All count as trials in the
# deflated Sharpe, so adding variants makes the bar higher, not lower.
VARIANTS = (
    "sma50",
    "sma100",
    "sma200",
    "tsmom90",
    "tsmom180",
    "ens",
    "sma50_vt",
    "ens_vt",
    "hold_vt",
)
ENSEMBLE = (20, 50, 100, 200)  # "ens": the share of these averages the close is above
VOL_TARGET = 0.50  # "_vt": scale a coin to this annual volatility (never above its 1/N)
VOL_WINDOW = 30  # days of returns in the realized volatility


def day_of(ms: int) -> str:
    return dt.datetime.fromtimestamp(ms / 1000, dt.UTC).strftime("%Y-%m-%d")


def load_closes(path: str) -> dict[str, float]:
    return {day_of(b.open_time_ms): b.close for b in load_csv(path)}


def realized_vol(closes: Sequence[float], i: int, window: int = VOL_WINDOW) -> float | None:
    """Annualized volatility of the daily log returns ending at close i."""
    if i < window:
        return None
    rets = [math.log(closes[k] / closes[k - 1]) for k in range(i - window + 1, i + 1)]
    mean = sum(rets) / window
    sd = math.sqrt(sum((r - mean) ** 2 for r in rets) / (window - 1))
    return sd * math.sqrt(DAYS_PER_YEAR)


def holding_share(closes: Sequence[float], i: int, variant: str) -> float:
    """Share (0..1) of a coin's 1/N slot the variant holds after close i."""
    base, _, overlay = variant.partition("_")
    if base == "hold":
        frac = 1.0
    elif base == "ens":
        frac = sum(1 for n in ENSEMBLE if signal(closes, i, f"sma{n}")) / len(ENSEMBLE)
    else:
        frac = 1.0 if signal(closes, i, base) else 0.0
    if overlay == "vt" and frac > 0:
        vol = realized_vol(closes, i)
        if vol:
            frac *= min(1.0, VOL_TARGET / vol)
    return frac


def signal(closes: Sequence[float], i: int, variant: str) -> bool | None:
    """Signal at the close of day i; None while the look-back is incomplete."""
    kind, n = (variant[:3], int(variant[3:])) if variant.startswith("sma") else ("mom", int(variant[5:]))
    if i < n:
        return None
    if kind == "sma":
        return closes[i] > sum(closes[i - n + 1 : i + 1]) / n
    return closes[i] > closes[i - n]


def calendar(series: dict[str, dict[str, float]]) -> list[str]:
    first = dt.date.fromisoformat(min(min(v) for v in series.values()))
    last = dt.date.fromisoformat(max(max(v) for v in series.values()))
    return [(first + dt.timedelta(days=i)).isoformat() for i in range((last - first).days + 1)]


def run(series: dict[str, dict[str, float]], variant: str, cost: float, lag: int = 1) -> dict:
    """Daily returns of the basket under variant ('hold' = always in)."""
    closes: dict[str, list[float]] = {sym: [] for sym in series}  # carried forward over gaps
    targets: list[dict[str, float]] = []  # the target read at each day's close
    held: dict[str, float] = {}
    returns, dates, exposure = [], [], []
    pending_cost = 0.0
    for d in calendar(series):
        for sym, s in series.items():
            if d in s:
                closes[sym].append(s[d])
            elif closes[sym]:
                closes[sym].append(closes[sym][-1])
        if held:  # day d's return of the weights held since the last close
            moves = {sym: closes[sym][-1] / closes[sym][-2] - 1.0 for sym in held}
            r = sum(w * moves[sym] for sym, w in held.items())
            returns.append(r - pending_cost)
            pending_cost = 0.0
            dates.append(d)
            exposure.append(sum(held.values()))
            if 1.0 + r > 0:
                held = {sym: w * (1.0 + moves[sym]) / (1.0 + r) for sym, w in held.items()}
        avail = [sym for sym in series if len(closes[sym]) > WARMUP]
        target = {}
        for sym in avail:
            c = closes[sym]
            target[sym] = holding_share(c, len(c) - 1, variant) / len(avail)
        targets.append(target)
        if len(targets) > lag:  # trade at this close to the target read lag days ago
            new = dict(targets[-1 - lag])
            # A coin with no bar today cannot trade: it keeps its held weight.
            for x in set(new) | set(held):
                if d not in series[x]:
                    if x in held:
                        new[x] = held[x]
                    else:
                        new.pop(x, None)
            if new or held:
                traded = sum(abs(new.get(x, 0.0) - held.get(x, 0.0)) for x in set(new) | set(held))
                if returns:  # the fee is paid on the book's value at this close
                    returns[-1] = (1.0 + returns[-1]) * (1.0 - cost * traded) - 1.0
                else:
                    pending_cost = cost * traded
                held = new
    return {"dates": dates, "returns": returns, "exposure": exposure}


def align(res: dict, dates: Sequence[str]) -> dict:
    """res re-indexed on dates (0 return and no exposure where it has none)."""
    r = dict(zip(res["dates"], res["returns"], strict=True))
    e = dict(zip(res["dates"], res["exposure"], strict=True))
    return {"dates": list(dates), "returns": [r.get(d, 0.0) for d in dates], "exposure": [e.get(d, 0.0) for d in dates]}


def equity(returns: Sequence[float]) -> list[float]:
    out, e = [], 1.0
    for r in returns:
        e *= 1.0 + r
        out.append(e)
    return out


def max_drawdown(returns: Sequence[float]) -> float:
    peak, worst = 1.0, 0.0
    for e in equity(returns):
        peak = max(peak, e)
        worst = max(worst, 1.0 - e / peak)
    return worst


def stats(returns: Sequence[float]) -> dict:
    n = len(returns)
    if n < 2:
        return {"cagr": None, "sharpe": None, "max_dd": None, "vol": None}
    total = equity(returns)[-1]
    mean = sum(returns) / n
    sd = math.sqrt(sum((r - mean) ** 2 for r in returns) / (n - 1))
    return {
        "total_return": total - 1.0,
        "cagr": total ** (DAYS_PER_YEAR / n) - 1.0 if total > 0 else -1.0,
        "vol": sd * math.sqrt(DAYS_PER_YEAR),
        "sharpe": (mean / sd * math.sqrt(DAYS_PER_YEAR)) if sd > 0 else 0.0,
        "max_dd": max_drawdown(returns),
    }


def by_year(dates: Sequence[str], returns: Sequence[float]) -> dict[str, float]:
    out: dict[str, float] = {}
    for d, r in zip(dates, returns, strict=True):
        out[d[:4]] = (1.0 + out.get(d[:4], 0.0)) * (1.0 + r) - 1.0
    return out


def evaluate(series: dict[str, dict[str, float]], cost: float, btc: str | None, lag: int = 1) -> dict:
    hold = run(series, "hold", cost, lag)
    dates = hold["dates"]
    half = len(dates) // 2
    rows = {}
    for v in VARIANTS:
        res = run(series, v, cost, lag)
        assert res["dates"] == dates
        rows[v] = res
    trial_sharpes = [per_period_sharpe(rows[v]["returns"]) for v in VARIANTS]

    def block(res: dict) -> dict:
        r = res["returns"]
        out = stats(r)
        out["first_half"] = stats(r[:half])
        out["second_half"] = stats(r[half:])
        out["years"] = by_year(dates, r)
        out["time_in_market"] = sum(res["exposure"]) / len(res["exposure"])
        return out

    result = {
        "start": dates[0],
        "end": dates[-1],
        "split": dates[half],
        "days": len(dates),
        "cost_bps": cost * 1e4,
        "lag_days": lag,
        "hold": block(hold),
        "variants": {},
    }
    if btc:
        result["btc"] = block(align(run({btc: series[btc]}, "hold", cost, lag), dates))
    h = result["hold"]
    for v in VARIANTS:
        r = rows[v]["returns"]
        b = block(rows[v])
        diff = [a - c for a, c in zip(r, hold["returns"], strict=True)]
        t = autocorr_adjusted_t_test(diff)
        b["excess_vs_hold"] = {"mean_daily": sum(diff) / len(diff), "p_value": t["p_value"]}
        b["deflated_sharpe"] = deflated_sharpe(r, trial_sharpes, effective_n=autocorr_adjusted_t_test(r)["effective_n"])
        reasons = []
        if b["cagr"] is None or b["cagr"] <= 0:
            reasons.append("CAGR not positive")
        for part in ("first_half", "second_half"):
            if b[part]["sharpe"] <= h[part]["sharpe"]:
                reasons.append(f"Sharpe not above hold in the {part.replace('_', ' ')}")
        if b["max_dd"] >= h["max_dd"]:
            reasons.append("drawdown not below hold")
        if b["deflated_sharpe"]["probability"] < 0.95:
            reasons.append("deflated Sharpe probability < 0.95")
        b["gate"] = {"pass": not reasons, "reasons": reasons}
        result["variants"][v] = b
    return result


def pct(x: float | None, d: int = 1) -> str:
    return "n/a" if x is None else f"{x * 100:.{d}f}%"


def num(x: float | None, d: int = 2) -> str:
    return "n/a" if x is None else f"{x:.{d}f}"


def report(res: dict, symbols: Sequence[str]) -> str:
    lines = [
        f"# Trend-following backtest, {res['start']} to {res['end']} (daily, spot)",
        "",
        "Research only, not investment advice. Read-only: public Binance spot bars, no credentials, no orders.",
        f"Basket: {', '.join(symbols)} at 1/N of the coins available; costs {res['cost_bps']:.0f} bps per unit "
        f"traded; signals traded {res['lag_days']} day(s) after the close that makes them; "
        f"halves split at {res['split']}.",
        "",
        "| Strategy | CAGR | Sharpe | Max DD | Sharpe 1st half | Sharpe 2nd half | In market | "
        "Excess/day vs hold (p) | Deflated Sharpe prob. | Gate |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    rows = [("hold (basket)", res["hold"])]
    if "btc" in res:
        rows.append(("BTC hold", res["btc"]))
    rows += list(res["variants"].items())
    for name, b in rows:
        ex = b.get("excess_vs_hold")
        ds = b.get("deflated_sharpe")
        gate = b.get("gate")
        lines.append(
            f"| {name} | {pct(b['cagr'])} | {num(b['sharpe'])} | {pct(b['max_dd'])} | "
            f"{num(b['first_half']['sharpe'])} | {num(b['second_half']['sharpe'])} | {pct(b['time_in_market'], 0)} | "
            f"{'' if not ex else pct(ex['mean_daily'], 3) + ' (' + num(ex['p_value']) + ')'} | "
            f"{'' if not ds else num(ds['probability'])} | {'' if not gate else ('PASS' if gate['pass'] else 'FAIL')} |"
        )
    years = sorted(res["hold"]["years"])
    lines += [
        "",
        "## Return by calendar year",
        "",
        "| Strategy | " + " | ".join(years) + " |",
        "|---|" + "---:|" * len(years),
    ]
    for name, b in rows:
        lines.append(f"| {name} | " + " | ".join(pct(b["years"].get(y), 0) for y in years) + " |")
    lines += ["", "## Gate failures", ""]
    for v, b in res["variants"].items():
        if not b["gate"]["pass"]:
            lines.append(f"- {v}: " + "; ".join(b["gate"]["reasons"]))
    if all(b["gate"]["pass"] is False for b in res["variants"].values()):
        lines.append("")
        lines.append("No variant passes.")
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Long-only trend-following basket backtest (research only).")
    ap.add_argument("--csv", action="append", required=True, help="SYMBOL=path to a daily CSV")
    ap.add_argument("--cost-bps", type=float, default=15.0)
    ap.add_argument("--lag", type=int, default=1, help="days between the signal close and the trade close")
    ap.add_argument("--out")
    ap.add_argument("--json")
    args = ap.parse_args(argv)
    series = {}
    for spec in args.csv:
        sym, _, path = spec.partition("=")
        series[sym.upper()] = load_closes(path)
    btc = "BTC" if "BTC" in series else None
    res = evaluate(series, args.cost_bps / 1e4, btc, max(0, args.lag))
    text = report(res, list(series))
    if args.out:
        with open(args.out, "w") as fh:
            fh.write(text)
    else:
        sys.stdout.write(text)
    if args.json:
        with open(args.json, "w") as fh:
            json.dump(res, fh, indent=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
