"""Daily PAPER trading of the sma50 trend rule on Binance TH baht pairs.

Research only, not investment advice. Read-only: public Binance TH daily
klines, no credentials, no orders, no exchange account.

The rule (see ``docs/research/momentum-2026-12-21/``): hold each of the
pairs at 1/N of the book while its daily close is above its 50-day average,
cash otherwise; a signal read at a day's close is traded at the next close;
15 bps per unit traded. ``momentum_backtest.run`` does the bookkeeping, so
paper and backtest use one engine.

Each run:

1. fetches the closed daily bars (the bar still open is dropped);
2. on the first run, records the paper start (the last closed day) in
   ``state.json``; nothing before it counts as paper results;
3. replays the rule and the held basket over all history and keeps the days
   after the start as the paper record;
4. appends one line per new closed day to ``journal.jsonl`` (idempotent) and
   flags any journaled day whose equity no longer matches the replay
   (revised exchange data);
5. writes ``report.md`` and ``report.json`` with today's signals, the
   weights held, and paper results against the held basket. After
   ``REVIEW_DAYS`` days the report says the review is due.

It exits 1 when the data cannot be fetched or is stale, so a timer's failed
unit shows it.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path

import momentum_backtest as mb
from data import _get_json

BASE_URL = "https://api.binance.th"
SYMBOLS = ("BTCTHB", "ETHTHB", "BNBTHB", "XRPTHB", "SOLTHB")
VARIANT = "sma50"
SIZED = "sma50_vt"  # the same rule with volatility sizing, tracked alongside (not traded)
COST_BPS = 15.0
LAG = 1
REVIEW_DAYS = 56
STALE_DAYS = 2

Fetcher = Callable[[str], list]


def fetch_klines(symbol: str, base_url: str = BASE_URL, timeout: float = 15.0) -> list:
    """Public daily klines (no auth). The base URL must be https."""
    if not base_url.startswith("https://"):
        raise ValueError(f"base URL must be https: {base_url!r}")
    return _get_json(f"{base_url}/api/v1/klines", {"symbol": symbol, "interval": "1d", "limit": 1000}, timeout)


def closed_closes(klines: list, now_ms: int) -> dict[str, float]:
    """{UTC date: close} of the bars whose close time has passed."""
    out = {}
    for row in klines:
        if int(row[6]) < now_ms:
            out[mb.day_of(int(row[0]))] = float(row[4])
    return out


def load(symbols: Sequence[str], fetch: Fetcher, now_ms: int) -> dict[str, dict[str, float]]:
    series = {}
    for sym in symbols:
        closes = closed_closes(fetch(sym), now_ms)
        if not closes:
            raise RuntimeError(f"{sym}: no closed daily bars")
        series[sym] = closes
    return series


def signals_at(series: dict[str, dict[str, float]], day: str) -> dict[str, bool | None]:
    """sma50 signal of each pair at the close of day (None: not enough history)."""
    out = {}
    for sym, s in series.items():
        closes = [c for d, c in sorted(s.items()) if d <= day]
        out[sym] = mb.signal(closes, len(closes) - 1, VARIANT) if closes else None
    return out


def evaluate(series: dict[str, dict[str, float]], start: str, cost: float = COST_BPS / 1e4) -> dict:
    strat = mb.run(series, VARIANT, cost, LAG)
    hold = mb.run(series, "hold", cost, LAG)
    sized = mb.run(series, SIZED, cost, LAG)
    dates = strat["dates"]
    if hold["dates"] != dates:
        raise RuntimeError("strategy and benchmark calendars differ")
    first = next((i for i, d in enumerate(dates) if d > start), len(dates))
    paper = strat["returns"][first:]
    paper_hold = hold["returns"][first:]
    paper_sized = sized["returns"][first:]
    last = max(max(s) for s in series.values())
    prev = (dt.date.fromisoformat(last) - dt.timedelta(days=1)).isoformat()
    return {
        "start": start,
        "last_closed_day": last,
        "paper_days": len(paper),
        "signals_today": signals_at(series, last),
        "held_since_this_close": signals_at(series, prev),
        "exposure_now": strat["exposure"][-1] if strat["exposure"] else 0.0,
        "paper": mb.stats(paper) | {"equity": mb.equity(paper)[-1] if paper else 1.0},
        "hold": mb.stats(paper_hold) | {"equity": mb.equity(paper_hold)[-1] if paper_hold else 1.0},
        "sized": mb.stats(paper_sized) | {"equity": mb.equity(paper_sized)[-1] if paper_sized else 1.0},
        "paper_dates": dates[first:],
        "paper_equity": mb.equity(paper),
        "hold_equity": mb.equity(paper_hold),
        "replay_before_start": {"sma50": mb.stats(strat["returns"][:first]), "hold": mb.stats(hold["returns"][:first])},
        "review_due": len(paper) >= REVIEW_DAYS,
    }


def update_journal(path: Path, res: dict) -> list[str]:
    """Append new days; return the journaled days whose equity changed."""
    known: dict[str, dict] = {}
    if path.exists():
        for line in path.read_text().splitlines():
            if line.strip():
                row = json.loads(line)
                known[row["date"]] = row
    replay = dict(zip(res["paper_dates"], zip(res["paper_equity"], res["hold_equity"], strict=True), strict=True))
    changed = [
        d
        for d, row in known.items()
        if d in replay and (abs(row["equity"] - replay[d][0]) > 1e-9 or abs(row["hold_equity"] - replay[d][1]) > 1e-9)
    ]
    new = [d for d in res["paper_dates"] if d not in known]
    with path.open("a") as fh:
        for d in new:
            row = {"date": d, "equity": replay[d][0], "hold_equity": replay[d][1]}
            if d == res["last_closed_day"]:
                row["signals"] = res["signals_today"]
            fh.write(json.dumps(row, sort_keys=True) + "\n")
    return changed


def fmt_pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x * 100:.2f}%"


def fmt_num(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.2f}"


def report(res: dict, changed: Sequence[str]) -> str:
    on = [s for s, v in res["signals_today"].items() if v]
    held = [s for s, v in res["held_since_this_close"].items() if v]
    p, h, z = res["paper"], res["hold"], res["sized"]
    lines = [
        f"# sma50 paper trading, {res['last_closed_day']}",
        "",
        "PAPER only: no orders, no account. Rule and evidence: `docs/research/momentum-2026-12-21/`.",
        "",
        f"- Paper start: {res['start']} ({res['paper_days']} days of results; review after {REVIEW_DAYS})",
        f"- Held into the next day (bought at this close from yesterday's signal): {', '.join(held) or 'cash'}",
        f"- Signal at this close (traded at the next close): {', '.join(on) or 'cash'}",
        "",
        "| Since start | Return | Max drawdown | Sharpe |",
        "|---|---:|---:|---:|",
        f"| sma50 paper | {fmt_pct(p['equity'] - 1)} | {fmt_pct(p.get('max_dd'))} | {fmt_num(p.get('sharpe'))} |",
        f"| sma50 with volatility sizing (tracked) | {fmt_pct(z['equity'] - 1)} | {fmt_pct(z.get('max_dd'))} | "
        f"{fmt_num(z.get('sharpe'))} |",
        f"| Basket held | {fmt_pct(h['equity'] - 1)} | {fmt_pct(h.get('max_dd'))} | {fmt_num(h.get('sharpe'))} |",
        "",
    ]
    rb = res["replay_before_start"]
    if rb["sma50"].get("sharpe") is not None:
        lines += [
            f"Replay on these baht pairs before the start: sma50 Sharpe {rb['sma50']['sharpe']:.2f}, "
            f"drawdown {fmt_pct(rb['sma50']['max_dd'])}; held basket Sharpe {rb['hold']['sharpe']:.2f}, "
            f"drawdown {fmt_pct(rb['hold']['max_dd'])}.",
            "",
        ]
    if res["review_due"]:
        lines += [
            f"**Review due:** {res['paper_days']} days of paper results. Compare with the backtest before any "
            "real money; the RUNBOOK micro-live prerequisites still apply.",
            "",
        ]
    if changed:
        lines += [f"**Data changed** for journaled days {', '.join(sorted(changed))}: the exchange revised bars.", ""]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None, fetch: Fetcher | None = None, now_ms: int | None = None) -> int:
    ap = argparse.ArgumentParser(description="Daily sma50 PAPER trading on Binance TH baht pairs (read-only).")
    ap.add_argument("--out-dir", required=True, help="state, journal and reports")
    ap.add_argument("--symbols", default=",".join(SYMBOLS))
    ap.add_argument("--base-url", default=BASE_URL)
    args = ap.parse_args(argv)
    now_ms = now_ms if now_ms is not None else int(time.time() * 1000)
    fetch = fetch or (lambda sym: fetch_klines(sym, args.base_url))
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    try:
        series = load([s.strip().upper() for s in args.symbols.split(",") if s.strip()], fetch, now_ms)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    last = max(max(s) for s in series.values())
    today = mb.day_of(now_ms)
    if (dt.date.fromisoformat(today) - dt.date.fromisoformat(last)).days > STALE_DAYS:
        print(f"error: last closed bar {last} is stale (today {today})", file=sys.stderr)
        return 1
    state_path = out / "state.json"
    if state_path.exists():
        state = json.loads(state_path.read_text())
    else:
        state = {"start": last, "variant": VARIANT, "cost_bps": COST_BPS, "lag": LAG, "symbols": list(series)}
        state_path.write_text(json.dumps(state, indent=2) + "\n")
    res = evaluate(series, state["start"])
    changed = update_journal(out / "journal.jsonl", res)
    text = report(res, changed)
    (out / "report.md").write_text(text)
    slim = {k: v for k, v in res.items() if k not in ("paper_dates", "paper_equity", "hold_equity")}
    (out / "report.json").write_text(json.dumps(slim | {"data_changed": sorted(changed)}, indent=2) + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
