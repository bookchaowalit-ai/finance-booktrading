"""Data of the long-run desk: download, vintages, parsing, quality checks and the aligned ``World``.

Research only: public files, no credentials, no account, no order endpoint. The Kenneth French files may be used
for statistics and charts but not handed on, so the raw files stay in ``--store`` and are never committed.

Each download is kept as a *vintage* (``<store>/vintages/<data month>-<sha>/``). The source rewrites history now and
then; the forward book needs to know what was known at the time, and ``revisions`` measures how much changed.

    python3 lr_data.py --store ~/.local/share/quant-desk-longrun            # fetch, check, print the report
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import io
import itertools
import json
import math
import re
import sys
import tempfile
import time
import urllib.request
import zipfile
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

FRENCH = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/{}_CSV.zip"
H15 = (
    "https://www.federalreserve.gov/datadownload/Output.aspx?rel=H15&series=bf17364827e38702b42a58cf8eaa3f78"
    "&lastobs=&from=&to=&filetype=csv&label=include&layout=seriescolumn&type=package"
)
H10_THB = "https://www.federalreserve.gov/releases/h10/hist/dat00_th.htm"
FILES = {
    "factors": "F-F_Research_Data_Factors",
    "daily": "F-F_Research_Data_Factors_daily",
    "five": "F-F_Research_Data_5_Factors_2x3",
    "umd": "F-F_Momentum_Factor",
    "industries": "30_Industry_Portfolios",
    "value": "6_Portfolios_2x3",
    "momentum": "6_Portfolios_ME_Prior_12_2",
    "variance": "Portfolios_Formed_on_VAR",
    "devx": "Developed_ex_US_3_Factors",
    "em": "Emerging_5_Factors",
}
STYLE = {  # series name -> (file, column)
    "VALUE_small": ("value", "SMALL HiBM"),
    "VALUE_big": ("value", "BIG HiBM"),
    "MOM_small": ("momentum", "SMALL HiPRIOR"),
    "MOM_big": ("momentum", "BIG HiPRIOR"),
    "LOWVAR": ("variance", "Lo 20"),
}
CLIENT = {"User-Agent": "quant-desk-research/1.0"}
STORE = Path("~/.local/share/quant-desk-longrun")


# ------------------------------------------------------------------ download


def http_get(url: str, tries: int = 3, timeout: float = 40.0) -> bytes:
    if not url.startswith("https://"):
        raise ValueError("https only")
    for k in range(tries):
        try:
            # The scheme is checked above and the hosts are constants of this file.
            with urllib.request.urlopen(urllib.request.Request(url, headers=CLIENT), timeout=timeout) as r:  # nosemgrep
                return r.read()
        except OSError:
            if k == tries - 1:
                raise
            time.sleep(2 * (k + 1))
    raise AssertionError("unreachable")


def fetch(store: Path, get=http_get, today: str | None = None) -> Path:
    """Download everything and keep it as a new vintage, unless nothing the desk uses has changed.

    Files that do not load or fail a blocking check are not kept.
    """
    urls = {f"{k}.zip": FRENCH.format(v) for k, v in FILES.items()} | {"h15.csv": H15, "thb.html": H10_THB}
    with ThreadPoolExecutor(4) as pool:
        blobs = dict(zip(urls, pool.map(get, urls.values()), strict=True))
    months, _ = section(unzip(blobs["factors.zip"]), 0)
    # The rate files grow every day, so only their month ends inside the French calendar count as a change.
    ten = month_end(ten_year(blobs["h15.csv"].decode("utf-8-sig")))
    thb = month_end(parse_h10(blobs["thb.html"].decode("latin1")))
    rates = json.dumps([{m: v for m, v in x.items() if m <= months[-1]} for x in (ten, thb)], sort_keys=True)
    digest = hashlib.sha256(
        b"".join(blobs[k] for k in sorted(blobs) if k.endswith(".zip")) + rates.encode()
    ).hexdigest()
    out = store / "vintages" / f"{months[-1]}-{digest[:12]}"
    if out.exists():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=months[-1], suffix=".part", dir=out.parent) as part:
        tmp = Path(part) / out.name  # a folder of its own, so that two downloads at once never mix
        tmp.mkdir()
        for name, blob in blobs.items():
            (tmp / name).write_bytes(blob)
        meta = {
            "data_through": months[-1],
            "sha256": digest,
            "fetched_at": today or dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        }
        (tmp / "meta.json").write_text(json.dumps(meta, indent=1))
        if bad := faults(load(tmp)):
            raise ValueError("download not kept: " + "; ".join(bad))
        try:
            tmp.rename(out)
        except OSError:
            if not out.exists():  # else another run has just kept the very same files
                raise
    return out


def vintages(store: Path) -> list[Path]:
    """Complete vintages, oldest first (by the time they were fetched)."""
    found = [p.parent for p in (store / "vintages").glob("*/meta.json") if not p.parent.name.endswith(".part")]
    return sorted(found, key=lambda p: json.loads((p / "meta.json").read_text())["fetched_at"])


# ------------------------------------------------------------------ parsing


def unzip(blob: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        return z.read(z.namelist()[0]).decode("latin1")


def ym(text: str) -> str:
    return f"{text[:4]}-{text[4:6]}"


def section(text: str, number: int, width: int = 6) -> tuple[list[str], dict[str, list[float | None]]]:
    """Table ``number`` of a French file whose row labels are ``width`` digits; percent become fractions.

    -99.99 and -999 mean missing. The first table is value-weighted monthly returns, which is what the desk uses.
    """
    seen, header, dates, rows = -1, None, [], []
    for line in text.splitlines():
        cells = [c.strip() for c in line.split(",")]
        if cells[0].isdigit() and len(cells[0]) == width and header:
            if not dates:
                seen += 1
            if seen == number:
                rows.append([None if float(c) <= -99.98 else float(c) / 100 for c in cells[1 : len(header) + 1]])
            dates.append(cells[0])
            continue
        if dates:
            if seen == number:
                break
            dates, header = [], None
        if not cells[0] and len(cells) > 1:
            header = cells[1:]
    if not rows:
        raise ValueError(f"no table {number}")
    labels = [ym(d) if width == 6 else f"{d[:4]}-{d[4:6]}-{d[6:]}" for d in dates]
    return labels, {h: [r[j] for r in rows] for j, h in enumerate(header)}


def parse_h15(text: str) -> dict[str, dict[str, float]]:
    """H.15 package file -> {day: {column id: percent}}; holidays are empty or ND."""
    rows = list(csv.reader(io.StringIO(text)))
    head = next(i for i, r in enumerate(rows) if r and r[0] == "Time Period")
    names = [c.removesuffix("_N.B") for c in rows[head][1:]]
    out = {}
    for r in rows[head + 1 :]:
        vals = {n: float(c) for n, c in zip(names, r[1:], strict=False) if re.fullmatch(r"-?\d+(\.\d+)?", c.strip())}
        if vals:
            out[r[0]] = vals
    return out


def ten_year(text: str) -> dict[str, float]:
    """10-year constant-maturity yield by day, as a fraction."""
    return {d: v["RIFLGFCY10"] / 100 for d, v in parse_h15(text).items() if "RIFLGFCY10" in v}


def parse_h10(page: str) -> dict[str, float]:
    """H.10 history page -> {day: baht per dollar}."""
    out = {}
    for d, v in re.findall(r"(\d{1,2}-[A-Z]{3}-\d{2})\s*</t[hd]>\s*<td[^>]*>\s*([\d.]+)", page, re.I):
        out[dt.datetime.strptime(d.title(), "%d-%b-%y").date().isoformat()] = float(v)
    return out


def month_end(daily: dict[str, float]) -> dict[str, float]:
    """Last value of each month."""
    return {d[:7]: daily[d] for d in sorted(daily)}


def par_bond_return(y0: float, y1: float, years: float = 10.0) -> float:
    """One-month return of a par Treasury bought at yield ``y0`` and sold one month later at ``y1`` (fractions).

    The bond pays ``y0`` a year in two coupons. One month later it is priced at ``y1`` for the remaining life,
    accrued interest included. Same idea as Swinkels (2019), with the exact price instead of duration and convexity.
    """
    n = round(years * 2)
    v = 1.0 / (1.0 + y1 / 2.0)
    first = 5.0 / 6.0  # five of the six months to the first coupon are left
    return sum(y0 / 2.0 * v ** (first + k) for k in range(n)) + v ** (first + n - 1) - 1.0


# ------------------------------------------------------------------ the aligned world


@dataclass
class World:
    """Monthly simple returns on one calendar. ``None`` means the series does not exist in that month."""

    months: list[str]
    series: dict[str, list[float | None]]
    days: list[list[tuple[float, float]]]  # per month: (market return, bill return) of each trading day
    factors: dict[str, list[float | None]] = field(default_factory=dict)
    thb: list[float | None] = field(default_factory=list)  # baht per dollar at the month end
    firms: dict[str, list[float | None]] = field(default_factory=dict)
    vintage: str = ""

    def __post_init__(self) -> None:
        self.index = {m: i for i, m in enumerate(self.months)}
        self.industries = [k for k in self.series if k.startswith("IND_")]

    def cut(self, last: int) -> World:
        """The world as it looked at the end of month ``last``."""
        n = last + 1
        return World(
            self.months[:n],
            {k: v[:n] for k, v in self.series.items()},
            self.days[:n],
            {k: v[:n] for k, v in self.factors.items()},
            self.thb[:n],
            {k: v[:n] for k, v in self.firms.items()},
            self.vintage,
        )


def load(path: Path) -> World:
    text = {k: unzip((path / f"{k}.zip").read_bytes()) for k in FILES}
    months, fac = section(text["factors"], 0)
    index = {m: i for i, m in enumerate(months)}

    def align(pairs) -> list[float | None]:
        out: list[float | None] = [None] * len(months)
        for m, v in pairs:
            if m in index:
                out[index[m]] = v
        return out

    rf = fac["RF"]
    series: dict[str, list[float | None]] = {
        "BILL": rf,
        "MKT": [a + b for a, b in zip(fac["Mkt-RF"], rf, strict=True)],
    }
    for name, key in (("DEVX", "devx"), ("EM", "em")):
        ms, tab = section(text[key], 0)
        excess = zip(ms, tab["Mkt-RF"], tab["RF"], strict=True)
        series[name] = align((m, None if a is None else a + b) for m, a, b in excess)
    ms, ind = section(text["industries"], 0)
    firms = {}
    _, counts = section(text["industries"], 2)
    for k in ind:
        series[f"IND_{k}"] = align(zip(ms, ind[k], strict=True))
        # Counts are parsed as percent like every other table, so they are scaled back.
        firms[f"IND_{k}"] = align((m, None if c is None else c * 100) for m, c in zip(ms, counts[k], strict=True))
    for name, (key, col) in STYLE.items():
        ms, tab = section(text[key], 0)
        series[name] = align(zip(ms, tab[col], strict=True))

    ten = ten_year((path / "h15.csv").read_text("utf-8-sig"))
    ends = month_end(ten)
    keys = sorted(ends)
    bond = [(b, par_bond_return(ends[a], ends[b])) for a, b in itertools.pairwise(keys)]
    series["BOND"] = align(bond)

    dates, day = section(text["daily"], 0, width=8)
    days: list[list[tuple[float, float]]] = [[] for _ in months]
    for d, a, b in zip(dates, day["Mkt-RF"], day["RF"], strict=True):
        if d[:7] in index:
            days[index[d[:7]]].append((a + b, b))

    factors = {}
    ms, five = section(text["five"], 0)
    for k in ("SMB", "HML", "RMW", "CMA"):
        factors[k] = align(zip(ms, five[k], strict=True))
    ms, umd = section(text["umd"], 0)
    factors["UMD"] = align(zip(ms, umd["Mom"], strict=True))
    thb = align(month_end(parse_h10((path / "thb.html").read_text("latin1"))).items())
    return World(months, series, days, factors, thb, firms, path.name)


# ------------------------------------------------------------------ quality


def check(w: World) -> list[dict]:
    """Every check as {check, ok, blocking, detail}. A blocking failure stops the desk."""
    out = []

    def add(name: str, ok: bool, detail: str, blocking: bool = True) -> None:
        out.append({"check": name, "ok": bool(ok), "blocking": blocking, "detail": detail})

    want, y, m = [], int(w.months[0][:4]), int(w.months[0][5:])
    for _ in w.months:
        want.append(f"{y}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    add(
        "calendar has no missing or repeated month",
        want == w.months,
        f"{w.months[0]} to {w.months[-1]}, {len(w.months)} months",
    )

    holes = []
    for k, s in w.series.items():
        idx = [i for i, v in enumerate(s) if v is not None]
        if not idx or idx[-1] - idx[0] + 1 != len(idx):
            holes.append(k)
    add("no hole inside a series", not holes, ", ".join(holes) or f"{len(w.series)} series")
    late = [k for k, s in w.series.items() if s[-1] is None]
    add("every series reaches the last month", not late, ", ".join(late) or w.months[-1])

    odd = [
        f"{k} {w.months[i]}"
        for k, s in w.series.items()
        for i, v in enumerate(s)
        if v is not None and not -0.9 < v < 2.0
    ]
    add("returns between -90 % and +200 %", not odd, "; ".join(odd[:5]) or "all")

    gaps = []
    for i, days in enumerate(w.days):
        if days:
            grown = math.prod(1 + a for a, _ in days) - 1
            gaps.append((abs(grown - w.series["MKT"][i]), w.months[i]))
    worst = max(gaps)
    add(
        "daily market returns compound to the monthly one",
        worst[0] < 0.005,
        f"largest gap {worst[0]:.2%} in {worst[1]}, median {sorted(gaps)[len(gaps) // 2][0]:.3%}",
    )
    short = [w.months[i] for i, d in enumerate(w.days) if len(d) < 15]
    add("at least 15 trading days in a month", not short, ", ".join(short) or "all")

    thin = {k: int(min(v for v in s if v is not None)) for k, s in w.firms.items()}
    few = {k: n for k, n in thin.items() if n < 5}
    add(
        "industries with at least 5 firms",
        not few,
        ", ".join(f"{k} {n}" for k, n in sorted(few.items())) or "all",
        blocking=False,
    )

    i = w.index.get("1962-02", 0)
    both = [(a, b) for a, b in zip(w.series["BOND"][i:], w.series["BILL"][i:], strict=True) if a is not None]
    mean = sum(a for a, _ in both) / len(both) * 12
    add(
        "Treasury return is plausible (3 % to 10 % a year)",
        0.03 < mean < 0.10,
        f"{mean:.2%} a year over {len(both)} months",
    )
    return out


def faults(w: World) -> list[str]:
    """The blocking checks that failed."""
    return [f"{q['check']}: {q['detail']}" for q in check(w) if q["blocking"] and not q["ok"]]


def newest(store: Path) -> World:
    """The world of the newest file in the store. Nothing is computed on data that fails a blocking check."""
    found = vintages(store.expanduser())
    if not found:
        raise SystemExit(f"no data in {store}: run lr_data.py first")
    w = load(found[-1])
    if bad := faults(w):
        raise SystemExit("data quality failed, nothing computed: " + "; ".join(bad))
    return w


def revisions(old: World, new: World) -> dict:
    """How far the source rewrote months that both vintages have."""
    changed, total, worst = 0, 0, (0.0, "")
    for k, s in new.series.items():
        for i, v in enumerate(s):
            j = old.index.get(new.months[i])
            u = old.series.get(k, [])[j] if j is not None and k in old.series else None
            if u is None or v is None:
                continue
            total += 1
            if abs(u - v) > 1e-9:
                changed += 1
                worst = max(worst, (abs(u - v), f"{k} {new.months[i]}"))
    return {
        "old": old.vintage,
        "new": new.vintage,
        "compared": total,
        "changed": changed,
        "largest": worst[0],
        "where": worst[1],
    }


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--store", type=Path, default=STORE)
    a = p.parse_args(argv)
    path = fetch(a.store.expanduser())
    w = load(path)
    rows = check(w)
    print(f"vintage {path.name}")
    for r in rows:
        print(f"{'ok  ' if r['ok'] else 'FAIL' if r['blocking'] else 'note'} {r['check']}: {r['detail']}")
    return int(any(r["blocking"] and not r["ok"] for r in rows))


if __name__ == "__main__":
    sys.exit(main())
