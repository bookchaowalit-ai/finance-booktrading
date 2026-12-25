"""Round LR1: choose a variant on the development part, then apply the gate fixed in registry/PREREGISTRATION.md.

python3 lr_calibrate.py --out <dir>      # first: how often does the gate pass noise?
python3 lr_round.py     --out <dir>      # then: the real data, once
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]

import lr_data  # noqa: E402
import lr_engine as eng  # noqa: E402
import lr_stats as st  # noqa: E402
from models import pbo_cscv  # noqa: E402

REGISTRY = json.loads((HERE / "registry/strategies.json").read_text())
T_FULL, T_STRESS, PBO_MAX, BLOCKS_MIN = 3.0, 2.0, 0.30, 0.60
POINTS = ("development", "evidence", "post_sample", "stress", "overfitting", "stability")


def label(v: dict) -> str:
    return ", ".join(f"{k} {x}" for k, x in v.items()) or "single"


def trial(w: lr_data.World, s: dict) -> dict:
    """Every simulation the gate needs. Variants that are not chosen are never run after the split."""
    a, b, z = w.index[s["start"]], w.index[s["split"]], len(w.months) - 1
    bills = w.series["BILL"]
    dev = [eng.run(w, s["key"], v, a, b) for v in s["variants"]]
    dev_ex = [st.excess(r["returns"], bills[a : b + 1]) for r in dev]
    pick = max(range(len(dev)), key=lambda j: st.sharpe(dev_ex[j]))
    v = s["variants"][pick]
    return {
        "pick": pick,
        "dev": dev,
        "dev_ex": dev_ex,
        "full": eng.run(w, s["key"], v, a, z),
        "double": eng.run(w, s["key"], v, a, z, cost_mult=2.0),
        "late": eng.run(w, s["key"], v, a, z, lag=1),
        "bench": eng.simulate(w, eng.benchmark_of(s["benchmark"], w), a, z),
        "bills": bills[a : z + 1],
        "split": b - a + 1,
    }


def judge(t: dict, edge: float = 0.0) -> dict:
    """The six points of the gate. ``edge`` adds a known yearly return to the strategy (calibration only)."""
    e = edge / 12.0
    ex = {k: [r + e - b for r, b in zip(t[k]["returns"], t["bills"], strict=True)] for k in ("full", "double", "late")}
    bench = st.excess(t["bench"]["returns"], t["bills"])
    n = t["split"]
    base = st.sharpe(bench)
    stat = {k: {"sharpe": st.sharpe(x), **st.alpha(x, bench)} for k, x in ex.items()}
    post = {"sharpe": st.sharpe(ex["full"][n:]), "bench": st.sharpe(bench[n:]), **st.alpha(ex["full"][n:], bench[n:])}
    dev = {"sharpe": st.sharpe(ex["full"][:n]), "bench": st.sharpe(bench[:n]), **st.alpha(ex["full"][:n], bench[:n])}
    pbo = pbo_cscv(t["dev_ex"])["pbo"] if len(t["dev_ex"]) > 1 else None
    won, total = st.blocks_won(ex["full"], bench)
    points = {
        "development": dev["sharpe"] > dev["bench"],
        "evidence": stat["full"]["t"] >= T_FULL,
        "post_sample": post["sharpe"] > post["bench"] and post["alpha"] > 0,
        "stress": all(stat[k]["sharpe"] > base and stat[k]["t"] >= T_STRESS for k in ("double", "late")),
        "overfitting": pbo is None or pbo <= PBO_MAX,
        "stability": won >= BLOCKS_MIN * total,
    }
    return {
        "status": "candidate" if all(points.values()) else "rejected",
        "failed": [k for k in POINTS if not points[k]],
        "points": points,
        "bench_sharpe": base,
        **stat,
        "dev": dev,
        "post": post,
        "pbo": pbo,
        "blocks": [won, total],
    }


def walk_forward(w: lr_data.World, s: dict) -> dict | None:
    """Information: each January take the variant with the best Sharpe on all earlier months."""
    if len(s["variants"]) < 2:
        return None
    a, z = w.index[s["start"]], len(w.months) - 1
    ex = [st.excess(eng.run(w, s["key"], v, a, z)["returns"], w.series["BILL"][a : z + 1]) for v in s["variants"]]
    bench = st.excess(
        eng.simulate(w, eng.benchmark_of(s["benchmark"], w), a, z)["returns"], w.series["BILL"][a : z + 1]
    )
    out, first = [], 120
    for t in range(first, z - a + 1, 12):
        best = max(range(len(ex)), key=lambda j: st.sharpe(ex[j][:t]))
        out += ex[best][t : t + 12]
    return {"sharpe": st.sharpe(out), "bench": st.sharpe(bench[first:]), **st.alpha(out, bench[first:])}


def details(w: lr_data.World, s: dict, t: dict) -> dict:
    """Portfolio analytics of the chosen variant; nothing here decides anything."""
    a = w.index[s["start"]]
    r, b, bills, n = t["full"]["returns"], t["bench"]["returns"], t["bills"], t["split"]
    ex = st.excess(r, bills)
    be = st.excess(b, bills)
    rest = [x - st.alpha(ex, be)["beta"] * y for x, y in zip(ex, be, strict=True)]
    corr = {}
    for k, f in w.factors.items():
        pairs = [(x, y) for x, y in zip(rest, f[a:], strict=True) if y is not None]
        corr[k] = st.correlation([x for x, _ in pairs], [y for _, y in pairs])
    return {
        "strategy": {"full": st.summary(r, bills), "post": st.summary(r[n:], bills[n:])},
        "benchmark": {"full": st.summary(b, bills), "post": st.summary(b[n:], bills[n:])},
        "exposure": t["full"]["exposure"],
        "turnover": t["full"]["turnover"],
        "cost": t["full"]["cost"],
        "drawdown_risk": {"strategy": st.drawdown_risk(r), "benchmark": st.drawdown_risk(b)},
        "factor_correlation": corr,
        "walk_forward": walk_forward(w, s),
    }


def abroad(w: lr_data.World) -> list[dict]:
    """Information: the trend rules on markets their variants were not chosen on."""
    out = []
    z = len(w.months) - 1
    for asset, first in (("DEVX", "1991-07"), ("EM", "1990-07")):
        a = w.index[first]
        bills = w.series["BILL"][a:]
        bench = st.excess(eng.simulate(w, eng.always({asset: 1.0}), a, z)["returns"], bills)
        for name, rule in (("sma 10", eng.sma(10, asset)), ("tsmom 12", eng.tsmom(12, asset))):
            x = st.excess(eng.simulate(w, rule, a, z)["returns"], bills)
            out.append(
                {"market": asset, "rule": name, "sharpe": st.sharpe(x), "bench": st.sharpe(bench), **st.alpha(x, bench)}
            )
    return out


def in_baht(w: lr_data.World) -> dict:
    """The US market since 2000 for someone who spends baht, without a hedge."""
    i = [k for k, v in enumerate(w.thb) if v is not None]
    a = i[0] + 1
    usd = w.series["MKT"][a:]
    thb = [(1 + r) * w.thb[a + j] / w.thb[a + j - 1] - 1 for j, r in enumerate(usd)]
    bills = w.series["BILL"][a:]
    return {"from": w.months[a], "usd": st.summary(usd, bills), "thb": st.summary(thb, bills)}


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--store", type=Path, default=lr_data.STORE)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args(argv)
    path = lr_data.vintages(a.store.expanduser())[-1]
    w = lr_data.load(path)
    quality = lr_data.check(w)
    if any(q["blocking"] and not q["ok"] for q in quality):
        print("data quality failed, no result written", file=sys.stderr)
        return 1
    w = w.cut(w.index[REGISTRY["data_end"]])
    rows = []
    for s in REGISTRY["strategies"]:
        t = trial(w, s)
        variants = [
            {"variant": label(v), "sharpe": st.sharpe(x)} for v, x in zip(s["variants"], t["dev_ex"], strict=True)
        ]
        rows.append({"id": s["id"], "name": s["name"], "split": s["split"], "chosen": label(s["variants"][t["pick"]]),
                     "chosen_index": t["pick"], "variants_dev": variants, **judge(t), **details(w, s, t)})  # fmt: skip
    report = {"round": REGISTRY["round"], "vintage": path.name, "quality": quality, "families": rows,
              "abroad": abroad(w), "baht": in_baht(w)}  # fmt: skip
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "report.json").write_text(json.dumps(report, indent=1) + "\n")
    print(f"{sum(r['status'] == 'candidate' for r in rows)} of {len(rows)} families meet the gate")
    return 0


if __name__ == "__main__":
    sys.exit(main())
