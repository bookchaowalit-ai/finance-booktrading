"""Turn the numbers of a round into ``report.md``: verdicts, evidence, analytics, calibration and risk models.

python3 lr_report.py --out <dir>      # reads calibration.json, report.json and risk.json there
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path


def pct(x: float, digits: int = 1) -> str:
    return f"{100 * x:.{digits}f} %"


def table(head: str, rows: list[list[str]]) -> list[str]:
    return [f"| {head} |", "|" + "---|" * (head.count("|") + 1), *(f"| {' | '.join(r)} |" for r in rows), ""]


def render(rep: dict, cal: dict, risk: dict) -> str:
    fam = rep["families"]
    passed = [f["id"] for f in fam if f["status"] == "candidate"]
    out = [
        f"# Long-run round {rep['round']}: {len(passed)} of {len(fam)} families meet the gate",
        "",
        f"Data vintage {rep['vintage']}. All returns are net of costs and fees. A backtest is not a forecast, and nothing",
        "here is a recommendation. Rules, costs and gate: `strategy/research/desk/longrun/registry/PREREGISTRATION.md`.",
        "",
        "## Verdicts",
        "",
        "Alpha and t are against the family's benchmark. Post is after the sample of the paper.",
        "",
    ]
    rows = []
    for f in fam:
        rows.append([
            f"{f['id']} {f['name']} ({f['chosen']})", f["status"], f"{f['full']['sharpe']:.2f} / {f['bench_sharpe']:.2f}",
            f"{pct(f['full']['alpha'])} (t {f['full']['t']:.1f})", f"{f['post']['sharpe']:.2f} / {f['post']['bench']:.2f}",
            f"{pct(f['post']['alpha'])} (t {f['post']['t']:.1f})", ", ".join(f["failed"]) or "none",
        ])  # fmt: skip
    out += table(
        "Family (variant) | Verdict | Sharpe / benchmark | Alpha a year | Post Sharpe / benchmark | Post alpha | Failed points",
        rows,
    )
    out += ["## Stress, overfitting and stability", ""]
    rows = []
    for f in fam:
        pbo = "one variant" if f["pbo"] is None else f"{f['pbo']:.2f}"
        rows.append([f["id"], f"{f['double']['sharpe']:.2f} (t {f['double']['t']:.1f})", f"{f['late']['sharpe']:.2f} (t {f['late']['t']:.1f})",
                     pbo, f"{f['blocks'][0]} of {f['blocks'][1]}"])  # fmt: skip
    out += table("Family | Sharpe, double costs | Sharpe, one period late | PBO | Ten-year blocks won", rows)
    out += ["## Return, risk and cost", "", "Full sample, chosen variant, benchmark after the slash.", ""]
    rows = []
    for f in fam:
        s, b = f["strategy"]["full"], f["benchmark"]["full"]
        d, e = f["drawdown_risk"]["strategy"], f["drawdown_risk"]["benchmark"]
        rows.append([f["id"], f"{pct(s['cagr'])} / {pct(b['cagr'])}", f"{pct(s['vol'])} / {pct(b['vol'])}",
                     f"{pct(s['max_drawdown'], 0)} / {pct(b['max_drawdown'], 0)}", f"{s['months_under_water']} / {b['months_under_water']}",
                     f"{pct(d['chance'], 0)} / {pct(e['chance'], 0)}", pct(f["exposure"], 0), f"{f['turnover']:.1f}", pct(f["cost"], 2)])  # fmt: skip
    out += table(
        "Family | Growth a year | Volatility | Worst fall | Months under water | Chance of a 30 % fall in 10 years | Invested | Traded a year | Trading cost a year",
        rows,
    )
    out += ["## Every variant on the development part", ""]
    out += table(
        "Family | Net Sharpe by variant",
        [[f["id"], ", ".join(f"{v['variant']}: {v['sharpe']:.2f}" for v in f["variants_dev"])] for f in fam],
    )
    out += ["## How far the gate can be trusted", "",
            f"{cal['worlds']} shuffled worlds in which no rule has an edge, then a known edge added to every strategy. "
            f"In {pct(cal['any_false_pass'])} of the worlds at least one family passed falsely.", ""]  # fmt: skip
    head = "Family | " + " | ".join(f"edge {pct(e, 0)}" for e in cal["edges"])
    out += table(head, [[k, *(pct(x, 0) for x in v)] for k, v in cal["pass_rate"].items()])
    out += ["Read it as: with a true edge of that size a year, the gate would have found it this often.", ""]
    out += ["## Information only", "", "Choosing the variant again each January on the past (walk-forward):", ""]
    rows = [[f["id"], f"{f['walk_forward']['sharpe']:.2f} / {f['walk_forward']['bench']:.2f}", f"{pct(f['walk_forward']['alpha'])} (t {f['walk_forward']['t']:.1f})"]
            for f in fam if f["walk_forward"]]  # fmt: skip
    out += table("Family | Sharpe / benchmark | Alpha a year", rows)
    out += ["If trading and holding were free:", ""]
    rows = [[f["id"], f"{f['without_costs']['sharpe']:.2f} / {f['without_costs']['bench']:.2f}",
             f"{pct(f['without_costs']['alpha'])} (t {f['without_costs']['t']:.1f})"] for f in fam]  # fmt: skip
    out += table("Family | Sharpe / benchmark | Alpha a year", rows)
    out += [
        "Asked after the first result: the trend rules against a constant share of the market with the same volatility.",
        "",
    ]
    rows = []
    for f in fam:
        if m := f["constant_mix"]:
            s = f["strategy"]
            rows.append([f["id"], pct(m["market_share"], 0), f"{pct(s['full']['cagr'])} / {pct(m['full']['cagr'])}",
                         f"{pct(s['full']['max_drawdown'], 0)} / {pct(m['full']['max_drawdown'], 0)}",
                         f"{pct(s['post']['max_drawdown'], 0)} / {pct(m['post']['max_drawdown'], 0)}",
                         f"{pct(f['drawdown_risk']['strategy']['chance'], 0)} / {pct(m['drawdown_risk']['chance'], 0)}"])  # fmt: skip
    out += table(
        "Family | Share | Growth a year | Worst fall | Worst fall, post | Chance of a 30 % fall in 10 years", rows
    )
    out += ["The timing rules on markets they were not chosen on:", ""]
    out += table("Market | Rule | Sharpe / holding it | Alpha a year",
                 [[a["market"], a["rule"], f"{a['sharpe']:.2f} / {a['bench']:.2f}", f"{pct(a['alpha'])} (t {a['t']:.1f})"] for a in rep["abroad"]])  # fmt: skip
    keys = list(fam[0]["factor_correlation"])
    out += ["Correlation of what the benchmark does not explain with known factors:", ""]
    out += table(
        "Family | " + " | ".join(keys), [[f["id"], *(f"{f['factor_correlation'][k]:.2f}" for k in keys)] for f in fam]
    )
    u, t = rep["baht"]["usd"], rep["baht"]["thb"]
    out += [f"US market since {rep['baht']['from']}: {pct(u['cagr'])} a year in dollars, {pct(t['cagr'])} in baht; volatility {pct(u['vol'])} and "
            f"{pct(t['vol'])}; worst fall {pct(u['max_drawdown'], 0)} and {pct(t['max_drawdown'], 0)}.", ""]  # fmt: skip
    out += ["## Risk models", "", f"One-day value at risk of the US market, {risk['from']} to {risk['to']}. Lowest quantile loss at 99 %: "
            f"`{risk['winner']}`.", ""]  # fmt: skip
    crises = list(risk["models"][0]["crises"])
    rows = [[m["model"], pct(m["level"], 0), f"{pct(m['breach_rate'], 2)} ({pct(m['expected_rate'], 0)})", f"{1e4 * m['quantile_loss']:.2f}",
             pct(m["breach_after_breach"], 0), *(f"{m['crises'][c]['breaches']} ({m['crises'][c]['expected']:.0f})" for c in crises)]
            for m in risk["models"]]  # fmt: skip
    out += table(
        "Model | Level | Breach rate (expected) | Quantile loss, bp | Breach the day after one | " + " | ".join(crises),
        rows,
    )
    out += ["## Data quality", ""]
    out += [
        f"- {'ok' if q['ok'] else 'FAIL' if q['blocking'] else 'note'}: {q['check']} ({q['detail']})"
        for q in rep["quality"]
    ]
    return "\n".join(out) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args(argv)
    parts = [json.loads((a.out / f"{k}.json").read_text()) for k in ("report", "calibration", "risk")]
    (a.out / "report.md").write_text(render(*parts))
    return 0


if __name__ == "__main__":
    sys.exit(main())
