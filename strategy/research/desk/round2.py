"""Past-data numbers of the round 2 rules, as information: no gate, no verdict.

    python3 round2.py --db ~/.local/share/quant-desk/market.db --out ../../../docs/research/quant-desk-round2-2026-12-25

Both ideas come from the results of round 1, so these days cannot judge them. Only the paper books can, from 2026-12-26
(``registry/PREREGISTRATION.md``, round 2). The two runs still count as trials. Research only.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path

from engine import Market, load
from round1 import HERE, PRIOR_REPORT, develop, judge, label, pct

ROUND1_REPORT = HERE.parents[2] / "docs/research/quant-desk-round1-2026-12-25/report.json"
KEEP = ("params", "deflated_sharpe", "excess_t_test", "sharpe_ci95", "full", "development", "holdout", "doubled_costs",
        "one_day_later", "benchmark", "by_year", "benchmark_by_year", "exposure", "turnover_per_year", "attribution")  # fmt: skip


def earlier_trials() -> list[float]:
    """The daily Sharpes of the 32 variants of round 1 and the 9 of 2026-12-21."""
    first = json.loads(ROUND1_REPORT.read_text())["families"].values()
    prior = json.loads(PRIOR_REPORT.read_text())["variants"].values()
    return [x for f in first for x in f["develop"]["daily_sharpes"]] + [
        v["deflated_sharpe"]["sharpe_per_period"] for v in prior
    ]


def past(m: Market, reg: dict, earlier: Sequence[float]) -> dict:
    """Each round 2 rule on the days of round 1. ``judge`` also returns a gate and a status; both are dropped."""
    dev_end, end = reg["split"]["dev_end"], reg["split"]["holdout_end"]
    rules = [s for s in reg["strategies"] if s.get("round") == 2]
    dev = {s["id"]: develop(m, s, dev_end) for s in rules}
    trials = [*earlier, *(x for d in dev.values() for x in d["daily_sharpes"])]
    out = {}
    for s in rules:
        got = judge(m, s, dev[s["id"]], trials, dev_end, end)
        out[s["id"]] = {"name": s["name"], "start": dev[s["id"]]["start"], **{k: got[k] for k in KEEP}}
    return {
        "round": 2,
        "verdict": "none: judged on forward days only",
        "split": reg["split"],
        "trials": len(trials),
        "data_sha256": m.fingerprint,
        "rules": out,
    }


def report(res: dict) -> str:
    lines = [
        f"# Quant desk round 2: past data as information, {res['trials']} trials counted",
        "",
        "**No verdict.** Both rules were written after reading the results of round 1 on these same days, so a good number "
        "here proves nothing. Only forward days from 2026-12-26 count. Rules: "
        "`strategy/research/desk/registry/PREREGISTRATION.md`, round 2.",
        "",
        "All numbers are net of fees, slippage and funding. Seen period: 2025-01-01 to "
        f"{res['split']['holdout_end']}, the holdout of round 1.",
        "",
        "| Rule | Days | CAGR | Sharpe | Max DD | Turnover a year |",
        "|---|---|---|---|---|---|",
    ]
    for k, r in res["rules"].items():
        for what, part in (("all", "full"), (f"to {res['split']['dev_end']}", "development"), ("seen period", "holdout")):
            for name, x in ((k, r[part]), (f"{k} benchmark `{r['benchmark']['name']}`", r["benchmark"][part])):
                turn = f"{r['turnover_per_year']:.1f}" if name == k and part == "full" else "-"
                # The Sharpe of a bill has no meaning: its daily return hardly moves.
                sharpe = "-" if "tbill" in name else f"{x['sharpe']:.2f}"
                lines.append(f"| {name} | {what} | {pct(x['cagr'])} | {sharpe} | {pct(x['max_dd'])} | {turn} |")
    for k, r in res["rules"].items():
        years = " | ".join(f"{y} {pct(x)} ({pct(r['benchmark_by_year'][y])})" for y, x in r["by_year"].items())
        lines += [
            "",
            f"## {k} {r['name']}",
            "",
            f"- Parameters: {label(r['params'])}; first day {r['start']}",
            f"- Deflated Sharpe probability with {res['trials']} trials: {r['deflated_sharpe']['probability']:.3f} "
            "(asks whether the Sharpe is above the best one expected from that many trials without skill, "
            "not whether the rule beats its benchmark)",
            f"- Daily lead over the benchmark: p = {r['excess_t_test']['p_value']:.2f}, not corrected",
            f"- Doubled costs: CAGR {pct(r['doubled_costs']['cagr'])}; one more day of delay: {pct(r['one_day_later']['cagr'])}",
            "- Sum of daily contributions: " + ", ".join(f"{n} {pct(x)}" for n, x in r["attribution"].items() if x),
            f"- Mean exposure (all legs added): {pct(r['exposure'], 0)}",
            f"- By year, benchmark in brackets: {years}",
        ]
    lines += [
        "",
        "The limits of round 1 apply: one exchange, daily closes, assumed slippage, no margin calls.",
        "",
        f"Data fingerprint: `{res['data_sha256'][:16]}`. Statistics derived from Binance market data (data.binance.vision, "
        "CC BY-NC-SA 4.0), the US Treasury and the Federal Reserve Board. This folder is shared under the same licence, "
        "for non-commercial use. Not investment advice.",
        "",
    ]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Past-data numbers of round 2 (information only, no orders).")
    ap.add_argument("--db", required=True)
    ap.add_argument("--out", required=True, help="folder for report.md and report.json")
    args = ap.parse_args(argv)
    reg = json.loads((HERE / "registry/strategies.json").read_text())
    res = past(load(args.db, reg["split"]["holdout_end"]), reg, earlier_trials())
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(json.dumps(res, indent=1) + "\n")
    (out / "report.md").write_text(report(res))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
