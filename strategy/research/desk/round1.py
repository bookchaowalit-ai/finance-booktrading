"""Run a pre-registered round: choose on development data, judge on the holdout, write the evidence.

    python3 round1.py --db ~/.local/share/quant-desk/market.db --out ../../../docs/research/quant-desk-round1-2026-12-25

The rules are in ``registry/PREREGISTRATION.md`` and the variants in ``registry/strategies.json``. The report
holds only derived statistics, never prices. Research only: a pass here means "worth paper trading", not
"profitable".
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import traceback
from collections.abc import Sequence
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]

from engine import Market, load, simulate, tbill  # noqa: E402
from models import bootstrap_ci, pbo_cscv  # noqa: E402
from momentum_backtest import by_year, stats  # noqa: E402
from rules import DEFAULT_START, STARTS, benchmark, make  # noqa: E402
from significance import autocorr_adjusted_t_test, deflated_sharpe, per_period_sharpe  # noqa: E402

PRIOR_REPORT = HERE.parents[2] / "docs/research/momentum-overlays-2026-12-21/report.json"
COMPARE_RETURN = ("cash", "tbill")  # benchmarks without a meaningful Sharpe
MIN_DSR, MAX_PBO, PBO_BLOCKS = 0.95, 0.30, 10


def label(params: dict) -> str:
    return ", ".join(f"{k} {v}" for k, v in params.items())


def run_benchmark(m: Market, name: str, params: dict, start: str, end: str) -> dict:
    if name == "tbill":
        return tbill(m, start, end)
    if name == "cash":
        days = m.days[m.index[start] + 1 : m.index[end] + 1]
        return {"days": days, "returns": [0.0] * len(days)}
    return simulate(m, benchmark(name, params), start, end)


def beats(name: str, strategy: Sequence[float], bench: Sequence[float]) -> bool:
    key = "cagr" if name in COMPARE_RETURN else "sharpe"
    return stats(strategy)[key] > stats(bench)[key]


def walk_forward(days: Sequence[str], trials: Sequence[Sequence[float]], first: int = 2020) -> list[float]:
    """Each year is held with the variant that had the best Sharpe on every day before it.

    The returns are spliced from the variants' own runs, so the trades of a switch at New Year are not charged.
    """
    out: list[float] = []
    for year in sorted({d[:4] for d in days if int(d[:4]) >= first}):
        a = next(i for i, d in enumerate(days) if d[:4] == year)
        b = next((i for i, d in enumerate(days) if d[:4] > year), len(days))
        if a < 180:
            continue
        best = max(range(len(trials)), key=lambda k: per_period_sharpe(trials[k][:a]))
        out += trials[best][a:b]
    return out


def develop(m: Market, s: dict, dev_end: str) -> dict:
    """Every variant on the development days, and the one with the best net Sharpe."""
    start = STARTS.get(s["id"], DEFAULT_START)
    runs = [simulate(m, make(s["id"], v), start, dev_end) for v in s["variants"]]
    trials = [r["returns"] for r in runs]
    best = max(range(len(runs)), key=lambda k: per_period_sharpe(trials[k]))
    wf = walk_forward(runs[0]["days"], trials)
    return {
        "start": start,
        "best": best,
        "daily_sharpes": [per_period_sharpe(t) for t in trials],
        "variants": [
            {"params": v, **stats(r["returns"]), "turnover_per_year": r["turnover_per_year"], "exposure": r["exposure"]}
            for v, r in zip(s["variants"], runs, strict=True)
        ],
        "pbo": pbo_cscv(trials, PBO_BLOCKS) if len(trials) > 1 else None,
        "walk_forward": stats(wf) if wf else None,
    }


def judge(m: Market, s: dict, dev: dict, trials: Sequence[float], dev_end: str, end: str) -> dict:
    """The chosen variant over the full sample, against its benchmark and the five points of the gate."""
    params, start, name = s["variants"][dev["best"]], dev["start"], s["benchmark"]
    full = simulate(m, make(s["id"], params), start, end)
    bench = run_benchmark(m, name, params, start, end)
    costs = simulate(m, make(s["id"], params), start, end, cost_mult=2.0)
    late = simulate(m, make(s["id"], params), start, end, lag=2)
    days, r, b = full["days"], full["returns"], bench["returns"]
    cut = sum(d <= dev_end for d in days)
    dsr = deflated_sharpe(r, trials, autocorr_adjusted_t_test(r)["effective_n"])
    pbo = dev["pbo"]["pbo"] if dev["pbo"] else None
    gate = {
        "1 development": stats(r[:cut])["cagr"] > 0 and beats(name, r[:cut], b[:cut]),
        "2 deflated Sharpe": dsr["probability"] >= MIN_DSR,
        "3 overfitting": None if pbo is None else pbo <= MAX_PBO,
        "4 holdout": stats(r[cut:])["total_return"] > 0 and beats(name, r[cut:], b[cut:]),
        "5 costs and delay": beats(name, costs["returns"], b) and beats(name, late["returns"], b),
    }
    diff = [x - y for x, y in zip(r, b, strict=True)]
    ci = bootstrap_ci(lambda ix: per_period_sharpe([r[i] for i in ix]) * math.sqrt(365), len(r), 20, 500)
    return {
        "params": params,
        "gate": gate,
        "status": "rejected" if any(v is False for v in gate.values()) else "paper",
        "deflated_sharpe": dsr,
        "excess_t_test": autocorr_adjusted_t_test(diff),
        "sharpe_ci95": ci,
        "full": stats(r),
        "development": stats(r[:cut]),
        "holdout": stats(r[cut:]),
        "doubled_costs": stats(costs["returns"]),
        "one_day_later": stats(late["returns"]),
        "benchmark": {
            "name": name,
            "full": stats(b),
            "development": stats(b[:cut]),
            "holdout": stats(b[cut:]),
        },
        "by_year": by_year(days, r),
        "benchmark_by_year": by_year(days, b),
        "exposure": full["exposure"],
        "turnover_per_year": full["turnover_per_year"],
        "attribution": full["parts"],
        "series": {"days": days, "returns": r, "benchmark": b},
    }


def run_round(m: Market, reg: dict, prior: Sequence[float]) -> dict:
    dev_end, end = reg["split"]["dev_end"], reg["split"]["holdout_end"]
    # Later rounds share the registry; they are not part of this one and must not change its trial count.
    reg = {**reg, "strategies": [s for s in reg["strategies"] if s.get("round", 1) == reg["round"]]}
    if len(prior) != reg["prior_trials"]:
        raise ValueError(f"expected {reg['prior_trials']} earlier trials, found {len(prior)}")
    out: dict[str, dict] = {}
    for s in reg["strategies"]:
        try:
            out[s["id"]] = {"name": s["name"], "develop": develop(m, s, dev_end)}
        except Exception:  # one broken family must not hide the others
            out[s["id"]] = {"name": s["name"], "error": traceback.format_exc(limit=3)}
        print(s["id"], "error" if "error" in out[s["id"]] else "developed", flush=True)
    trials = [x for v in out.values() if "develop" in v for x in v["develop"]["daily_sharpes"]] + list(prior)
    complete = not any("error" in v for v in out.values())
    for s in reg["strategies"]:
        row = out[s["id"]]
        if "error" in row or not complete:
            continue
        try:
            row["result"] = judge(m, s, row["develop"], trials, dev_end, end)
        except Exception:
            row["error"] = traceback.format_exc(limit=3)
    if any("error" in v for v in out.values()):  # also when judging failed: no family keeps a verdict
        for v in out.values():
            v.pop("result", None)
    for k, v in out.items():
        print(k, v["result"]["status"] if "result" in v else "no verdict", flush=True)
    return {
        "round": reg["round"],
        "split": reg["split"],
        "trials": len(trials),
        "data_sha256": m.fingerprint,
        "families": out,
    }


def pct(x: float | None, d: int = 1) -> str:
    return "n/a" if x is None else f"{x * 100:.{d}f}%"


def report(res: dict, reg: dict) -> str:
    fam = {s["id"]: s for s in reg["strategies"]}
    done = {k: v for k, v in res["families"].items() if "result" in v}
    order = sorted(done, key=lambda k: -done[k]["result"]["deflated_sharpe"]["probability"])
    passed = [k for k in order if done[k]["result"]["status"] == "paper"]
    lines = [
        f"# Quant desk round {res['round']}: {len(res['families'])} families, {res['trials']} trials counted",
        "",
        f"**{len(passed)} of {len(res['families'])} families pass the gate** ({', '.join(passed) or 'none'}). A pass means "
        "worth paper trading. It does not mean the strategy is profitable."
        if done
        else "**No verdict for any family:** at least one of them failed to run, so the round is incomplete.",
        "",
        f"Development to {res['split']['dev_end']}, holdout to {res['split']['holdout_end']}. All numbers are net of "
        "fees, slippage and funding, on a universe that includes delisted coins. Rules: "
        "`strategy/research/desk/registry/PREREGISTRATION.md`, committed before the run.",
        "",
        "## Leaderboard (by deflated Sharpe probability)",
        "",
        "| Family | Chosen variant | Sharpe dev | Benchmark dev | Sharpe holdout | Benchmark holdout | Holdout return | Max DD | DSR prob. | PBO | Status |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for k in order:
        r, b = done[k]["result"], done[k]["result"]["benchmark"]
        pbo = done[k]["develop"]["pbo"]
        lines.append(
            f"| {k} {fam[k]['name']} | {label(r['params'])} | {r['development']['sharpe']:.2f} | "
            f"{b['development']['sharpe']:.2f} | {r['holdout']['sharpe']:.2f} | {b['holdout']['sharpe']:.2f} | "
            f"{pct(r['holdout']['total_return'])} | {pct(r['full']['max_dd'], 0)} | {r['deflated_sharpe']['probability']:.3f} | "
            f"{'one variant' if pbo is None else format(pbo['pbo'], '.2f')} | {r['status']} |"
        )
    lines += ["", "For `S04` and `S07` the benchmark is a bill or cash, so the gate compares returns, not Sharpe.", ""]
    for k in res["families"]:
        v = res["families"][k]
        lines += [f"## {k} {v['name']}", ""]
        if "result" not in v:
            lines += [
                "No verdict.",
                "",
                "```",
                v.get("error", "Another family failed, so trials are incomplete."),
                "```",
                "",
            ]
            continue
        r, d = v["result"], v["develop"]
        failed = [g for g, ok in r["gate"].items() if ok is False]
        lines += [
            f"- Rule: {fam[k]['rule']}",
            f"- Would be false if: {fam[k]['falsified_if']}",
            f"- Verdict: **{r['status']}**" + (f", fails point {'; '.join(failed)}" if failed else ", all points met"),
            f"- Full sample from {d['start']}: CAGR {pct(r['full']['cagr'])} against {pct(r['benchmark']['full']['cagr'])} for "
            f"`{r['benchmark']['name']}`; Sharpe {r['full']['sharpe']:.2f} (95% interval {r['sharpe_ci95'][0]:.2f} to "
            f"{r['sharpe_ci95'][1]:.2f}) against {r['benchmark']['full']['sharpe']:.2f}",
            f"- Daily lead over the benchmark: p = {r['excess_t_test']['p_value']:.2f}",
            f"- Doubled costs: Sharpe {r['doubled_costs']['sharpe']:.2f}; one more day of delay: {r['one_day_later']['sharpe']:.2f}",
            "- Sum of daily contributions: " + ", ".join(f"{n} {pct(x, 0)}" for n, x in r["attribution"].items() if x),
            f"- Turnover {r['turnover_per_year']:.0f} times a year, mean exposure {pct(r['exposure'], 0)}",
        ]
        if d["walk_forward"]:
            lines.append(
                f"- Walk-forward 2020 to 2024 (a change of variant at New Year is not charged): Sharpe {d['walk_forward']['sharpe']:.2f}, CAGR {pct(d['walk_forward']['cagr'])}"
            )
        lines += [
            "",
            "| Variant (development only) | CAGR | Sharpe | Max DD | Turnover a year |",
            "|---|---|---|---|---|",
        ]
        lines += [
            f"| {label(x['params'])} | {pct(x['cagr'])} | {x['sharpe']:.2f} | {pct(x['max_dd'], 0)} | {x['turnover_per_year']:.0f} |"
            for x in d["variants"]
        ]
        years = " | ".join(f"{y} {pct(x, 0)} ({pct(r['benchmark_by_year'][y], 0)})" for y, x in r["by_year"].items())
        lines += ["", f"By year, benchmark in brackets: {years}", ""]
    lines += [
        "## Limits",
        "",
        "- One exchange, daily closes, no order book: capacity and intraday risk are not measured. Slippage is an assumption.",
        "- Funding of a day is applied to the notional at the previous close, not to the mark price of each settlement, and "
        "a missing rate counts as zero.",
        "- The carry test has no margin calls or exchange failure. A real carry book can be liquidated on one leg.",
        "- The ideas come from papers whose authors saw most of these years. Only forward paper trading is free of that.",
        "",
        f"Data fingerprint: `{res['data_sha256'][:16]}`. Statistics derived from Binance market data (data.binance.vision, "
        "CC BY-NC-SA 4.0), the US Treasury and the Federal Reserve Board. This folder is shared under the same licence, "
        "for non-commercial use. Not investment advice.",
        "",
    ]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run the registered round (research only, no orders).")
    ap.add_argument("--db", required=True)
    ap.add_argument("--out", required=True, help="folder for report.md and report.json")
    ap.add_argument("--series", help="file for the daily series, kept out of the repository")
    args = ap.parse_args(argv)
    reg = json.loads((HERE / "registry/strategies.json").read_text())
    prior = [
        v["deflated_sharpe"]["sharpe_per_period"] for v in json.loads(PRIOR_REPORT.read_text())["variants"].values()
    ]
    res = run_round(load(args.db, reg["split"]["holdout_end"]), reg, prior)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    series = {k: v["result"].pop("series") for k, v in res["families"].items() if "result" in v}
    if args.series:
        Path(args.series).expanduser().write_text(json.dumps(series))
    (out / "report.json").write_text(json.dumps(res, indent=1) + "\n")
    (out / "report.md").write_text(report(res, reg))
    return 1 if any("error" in v for v in res["families"].values()) else 0


if __name__ == "__main__":
    raise SystemExit(main())
