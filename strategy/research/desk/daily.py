"""Daily run of the quant desk: collect, check the data, trade the paper books, reconcile, write the report.

    python3 daily.py --state ~/.local/share/quant-desk            # what the timer runs
    python3 daily.py --state ~/.local/share/quant-desk --no-collect

Stops with an error, and trades nothing, when the data of the last closed day is incomplete. The report is in Thai
for the owner and stays on the machine: it holds numbers derived from exchange data that may not be handed on.
Research only. There is no order endpoint, no key and no account in this folder.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import sys
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]

import collect  # noqa: E402
import paper  # noqa: E402
import risk  # noqa: E402
from engine import FEE, Market, load, slippage  # noqa: E402
from models import har_fit, har_forecast  # noqa: E402
from rules import CARRY_CAPITAL, mean_funding  # noqa: E402

REG = HERE / "registry"
MIN_COVERAGE = 0.95
HOLD_DAYS = 30  # a simulated carry trade spreads its entry and exit cost over this many days
STALE_DAYS = {"USDBROAD": 14, "TBILL3M": 7, "FNG": 4}


class DataNotReady(Exception):
    """The last closed day is not complete: trading on it would record false signals."""


def read(name: str) -> dict:
    return json.loads((REG / name).read_text())


def check_data(
    db, day: str, held: Sequence[str] = (), since: str | None = None, open_keys: Iterable[tuple[str, str]] = ()
) -> list[str]:
    """Raise when the days ``since`` to ``day`` cannot be traded; return warnings that do not stop the run.

    ``open_keys`` are the (market, symbol) held or ordered. One whose bar or funding is missing on the last day stops the
    run once. The collector asks again; a day later whatever is still missing is taken as the exchange reports it: no
    bar means delisted, no payment means zero.
    """
    since = min(since or day, day)
    count = dict(
        db.execute("SELECT day, COUNT(*) FROM bars WHERE market='spot' AND day>=? GROUP BY day", (_shift(since, -1),))
    )
    d = since
    while d <= day:
        now, before = count.get(d, 0), count.get(_shift(d, -1), 0)
        if not now or now < MIN_COVERAGE * before:
            raise DataNotReady(f"{d}: {now} spot bars against {before} the day before")
        for what, query in (
            ("perpetual bars", "SELECT 1 FROM bars WHERE market='perp' AND symbol='BTCUSDT' AND day=?"),
            ("funding", "SELECT 1 FROM funding WHERE symbol='BTCUSDT' AND day=?"),
        ):
            if not db.execute(query, (d,)).fetchone():
                raise DataNotReady(f"{d}: no BTCUSDT row in {what}")
        d = _shift(d, 1)
    for market, symbol in sorted(open_keys):
        q = "SELECT MAX(day) FROM bars WHERE market=? AND symbol=? AND day<=?"
        last_bar = db.execute(q, (market, symbol, day)).fetchone()[0]
        if last_bar == _shift(day, -1):
            raise DataNotReady(f"{day}: no {market} bar yet for {symbol}, which is held or ordered")
        if market == "perp" and last_bar == day:
            q = "SELECT day, n FROM funding WHERE symbol=? AND day BETWEEN ? AND ?"
            paid = dict(db.execute(q, (symbol, _shift(day, -7), day)))
            earlier = [n for d, n in paid.items() if d < day]
            if earlier and paid.get(day, 0) < min(earlier):
                raise DataNotReady(f"{day}: funding of {symbol} is incomplete")
    failed: set[str] = set()
    for part in ("spot", "perp", "funding"):
        row = db.execute("SELECT failures FROM runs WHERE part=? ORDER BY rowid DESC LIMIT 1", (part,)).fetchone()
        failed |= set(json.loads(row[0])) if row else set()
    if lost := sorted(failed & set(held)):
        raise DataNotReady(f"{day}: fetch failed for held or ranked {', '.join(lost)}")
    warnings = [f"ดึงข้อมูลไม่ได้ {len(failed)} เหรียญ (ไม่ใช่ตัวที่ถือหรือติดอันดับ)"] if failed else []
    for series, limit in STALE_DAYS.items():
        last = db.execute("SELECT MAX(day) FROM macro WHERE series=?", (series,)).fetchone()[0]
        if not last or last < _shift(day, -limit):
            warnings.append(f"ข้อมูล {series} ค้างที่ {last}")
    return warnings


def _shift(day: str, n: int) -> str:
    return (dt.date.fromisoformat(day) + dt.timedelta(days=n)).isoformat()


# ------------------------------------------------------------------ market view


def carry_table(m: Market, t: int, bill: float) -> list[dict]:
    """Simulated carry on the ten most traded coins: funding on capital, less the round trip and the bill."""
    out = []
    for x in m.ranked(t):
        p = m.find("perp", x.symbol, t)
        f = mean_funding(m, x.symbol, t) if p else None
        if f is None:
            continue
        trip = 2 * (FEE["spot"] + slippage(x, t) + FEE["perp"] + slippage(p, t))
        gross = f * 365 / CARRY_CAPITAL
        cost = trip * 365 / HOLD_DAYS / CARRY_CAPITAL
        out.append({"symbol": x.symbol, "gross": gross, "cost": cost, "net": gross - cost, "lead": gross - cost - bill})
        if len(out) == 10:
            break
    return sorted(out, key=lambda r: -r["net"])


def market_view(db, m: Market) -> dict:
    t = len(m.days) - 1
    top = m.ranked(t)[:30]
    closes = [x.closes(t, 50) for x in top]
    above = [c[-1] > sum(c) / 50 for c in closes if c]
    btc = m.find("spot", "BTCUSDT", t)
    hl = db.execute(
        "SELECT high, low FROM bars WHERE market='spot' AND symbol='BTCUSDT' AND day<=? ORDER BY day", (m.days[t],)
    )
    # Parkinson variance of each day: (ln H/L)^2 / (4 ln 2)
    rv = [math.log(h / lo) ** 2 / (4 * math.log(2)) for h, lo in hl][-1500:]
    bill = m.macro_at("TBILL3M", t)[-1] / 100
    at = db.execute("SELECT MAX(at) FROM quotes").fetchone()[0]
    quotes = db.execute("SELECT symbol, spread_bps, bid_depth, ask_depth FROM quotes WHERE at=?", (at,)).fetchall()
    wide = []
    for s, spread, *_ in quotes:
        x = m.find("spot", s, t)
        if x and spread / 2 > slippage(x, t) * 1e4:
            wide.append((s, spread / 2, slippage(x, t) * 1e4))
    dollar = m.macro_at("USDBROAD", t)
    return {
        "btc": btc.px(t),
        "btc_7d": btc.px(t) / btc.px(t - 7) - 1,
        "breadth": sum(above) / len(above),
        "vol_now": math.sqrt(sum(rv[-7:]) / 7 * 365),
        "vol_next": math.sqrt(har_forecast(rv, har_fit(rv)) * 365),
        "fear_greed": m.macro_at("FNG", t)[-1],
        "dollar_below_average": dollar[-1] < sum(dollar[-50:]) / 50,
        "bill": bill,
        "carry": carry_table(m, t, bill),
        "quotes_at": at,
        "spreads": sorted((s, sp, min(b, a)) for s, sp, b, a in quotes),
        "wider_than_assumed": wide,
    }


# ------------------------------------------------------------------ report


def pct(x: float | None, d: int = 2) -> str:
    return "-" if x is None else f"{x * 100:+.{d}f}%"


def dsr(p: float | None) -> str:
    return "-" if p is None else "ต่ำกว่า 1%" if p < 0.01 else f"{p * 100:.0f}%"


STATUS = {
    "registered": "ลงทะเบียน",
    "forward": "รอผลล่วงหน้า",
    "rejected": "ไม่ผ่าน",
    "paper": "ทดสอบล่วงหน้า",
    "validated": "ยืนยันแล้ว",
    "retired": "เลิก",
}


def report(day: str, books: Sequence[dict], view: Mapping, checks: Mapping[str, dict], warnings: Sequence[str]) -> str:
    strategies = {s["id"]: s for s in read("strategies.json")["strategies"]}
    evidence = {b["id"]: b for b in read("books.json")["books"]}
    for b in books:  # registered for round 2: a latched kill switch is a rejection at once
        s = strategies[evidence[b["id"]]["strategy"]]
        if b.get("killed") and s["status"] == "forward":
            s["status"] = "rejected"
    experiments, products, backlog = read("experiments.json"), read("products.json"), read("backlog.json")
    passed = [s for s in strategies.values() if s["status"] in ("paper", "validated")]
    rejected, waiting = ([s["id"] for s in strategies.values() if s["status"] == k] for k in ("rejected", "forward"))
    broken = {k: v["problems"] for k, v in checks.items() if not v["ok"]}
    dead = [b["id"] for b in books if b.get("killed")]
    best = [r for r in view["carry"] if r["lead"] > 0]
    recent = sorted(experiments["experiments"], key=lambda e: e["date"], reverse=True)[:5]
    lines = [
        f"# รายงานโต๊ะวิจัยการเงิน {day} (ปิดวัน UTC)",
        "",
        f"**สรุป:** กลยุทธ์ที่ผ่านเกณฑ์หลักฐาน {len(passed)} จาก {len(strategies)} · สมุดจำลองเดินอยู่ {len(books) - len(dead)} เล่ม · "
        f"กระทบยอด{'ไม่ตรง ' + str(len(broken)) + ' เล่ม' if broken else 'ตรงทุกเล่ม'} · เงินจริงที่ใช้: ไม่มี",
        "",
    ]
    lines += [f"- ⚠️ {w}" for w in warnings]
    lines += [f"- ⚠️ {k}: {'; '.join(p)}" for k, p in broken.items()]
    lines += ["", "## 1. ข้อค้นพบล่าสุด", ""]
    lines += [f"- {e['date']} {e['id']}: {e['finding_th']}" for e in recent]
    lines += [
        "",
        "## 2. ผลทดลองล่วงหน้า (เงินจำลอง)",
        "",
        f"สมุดเหล่านี้เดินเพื่อเก็บหลักฐานเท่านั้น ไม่ใช่ตัวเลือกสำหรับเงินจริง กลยุทธ์ที่ไม่ผ่านเกณฑ์ {len(rejected)} ตัว "
        f"รอผลล่วงหน้าและยังไม่ตัดสิน {len(waiting)} ตัว ({', '.join(waiting) or 'ไม่มี'})",
        "",
        "| สมุด | วัน | สุทธิ | ตัวเทียบ | ลงลึกสุด | ราคา | funding | ค่าธรรมเนียม | ลื่นราคา | สถานะ |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for b in books:
        if not b["days"] and "net_return" not in b:
            lines.append(f"| {b['id']} | 0 | - | - | - | - | - | - | - | รอวันแรก |")
            continue
        a = b["attribution"]
        state = f"หยุด {b['killed']}" if b["killed"] else "เดินอยู่"
        lines.append(
            f"| {b['id']} | {b['days']} | {pct(b['net_return'])} | {pct(b['benchmark_return'])} | {pct(-b['max_drawdown'])} | "
            f"{pct(a['price'])} | {pct(a['funding'])} | {pct(a['fees'])} | {pct(a['slippage'])} | {state} |"
        )
    lines += [
        "",
        "## 3. อันดับกลยุทธ์ตามหลักฐาน",
        "",
        "เรียงตามโอกาสที่ผลไม่ใช่โชค (deflated Sharpe) ไม่ได้เรียงตามกำไร ต้อง 95% ขึ้นไปและผ่านข้ออื่นด้วย "
        "ตัวที่รอผลล่วงหน้าไม่มีตัวเลข เพราะใช้ข้อมูลอดีตตัดสินไม่ได้",
        "",
        "| กลยุทธ์ | โอกาสไม่ใช่โชค | ผลช่วงที่กันไว้ | สถานะ |",
        "|---|---|---|---|",
    ]
    for k in sorted(evidence, key=lambda k: -(evidence[k]["evidence"]["dsr"] or 0.0)):
        e =evidence[k]["evidence"]
        s = strategies[evidence[k]["strategy"]]
        lines.append(
            f"| {s['id']} {s['name']} | {dsr(e['dsr'])} | {pct(e['holdout_return'], 1)} | {STATUS[s['status']]} |"
        )
    lines += [
        "",
        "## 4. ตลาดและโอกาสจำลอง",
        "",
        f"- BTC {view['btc']:,.0f} USDT ({pct(view['btc_7d'], 1)} ใน 7 วัน) · เหรียญใหญ่ 30 ตัวที่อยู่เหนือค่าเฉลี่ย 50 วัน {view['breadth'] * 100:.0f}%",
        f"- ความผันผวน BTC ต่อปี: 7 วันล่าสุด {view['vol_now'] * 100:.0f}% คาดพรุ่งนี้ {view['vol_next'] * 100:.0f}% (แบบจำลอง HAR)",
        f"- ดัชนีกลัว/โลภ {view['fear_greed']:.0f} · ดอลลาร์{'ต่ำกว่า' if view['dollar_below_average'] else 'สูงกว่า'}ค่าเฉลี่ย 50 วัน · "
        f"ตั๋วเงินคลังสหรัฐ 3 เดือน {view['bill'] * 100:.2f}% ต่อปี",
        f"- เก็บ funding แบบจำลอง (ถือ {HOLD_DAYS} วัน หักค่าเข้าออก): "
        + (
            f"ชนะตั๋วเงินคลัง {len(best)} จาก {len(view['carry'])} เหรียญ ได้แก่ "
            + ", ".join(f"{r['symbol']} {pct(r['net'], 1)}" for r in best[:5])
            if best
            else f"ไม่มีเหรียญไหนใน {len(view['carry'])} ตัวชนะตั๋วเงินคลัง"
        ),
        f"- สมุดคำสั่งซื้อขาย {len(view['spreads'])} คู่: "
        + (
            "ส่วนต่างราคากว้างกว่าที่ใช้ในการทดสอบ: "
            + ", ".join(f"{s} ({a:.1f} เทียบ {b:.0f} bps)" for s, a, b in view["wider_than_assumed"])
            if view["wider_than_assumed"]
            else "ส่วนต่างราคาไม่เกินค่าลื่นราคาที่ใช้ในการทดสอบ"
        ),
        "",
        "## 5. ความเสี่ยง",
        "",
        "| สมุด | ถือรวม | สุทธิ | เหรียญทั้งหมดลง 30% | แย่สุดในทุกสถานการณ์ |",
        "|---|---|---|---|---|",
    ]
    for b in books:
        if b.get("positions"):
            e, s = risk.exposure(b["positions"]), risk.stress(b["positions"])
            worst = min(s, key=lambda k: s[k])
            lines.append(
                f"| {b['id']} | {e['gross'] * 100:.0f}% | {e['net'] * 100:.0f}% | {pct(s['all coins -30 %'], 1)} | {pct(s[worst], 1)} ({worst}) |"
            )
    if not any(b.get("positions") for b in books):
        lines.append("| - | ยังไม่มีของในมือ | | | |")
    lines += ["", f"สวิตช์หยุดที่ทำงานแล้ว: {', '.join(dead) or 'ไม่มี'} (โค้ดปลดเองไม่ได้)", "", "## 6. ติดขัดและงานต่อไป", ""]
    lines += [f"- ติด: {x['th']}" for x in backlog["blockers"]]
    lines += [f"- ต่อไป: {x['th']}" for x in backlog["next"]]
    lines += ["", "## 7. สินค้า", ""]
    lines += [f"- {p['name_th']}: {p['state_th']}" for p in products["products"]]
    sales = [s for p in products["products"] for s in p["sales"]]
    total = sum(s["thb"] for s in sales)
    lines += [
        "",
        "## 8. เงินจริง (แยกกันสองเรื่อง)",
        "",
        f"- รายได้จากสินค้าของโต๊ะนี้ที่มีหลักฐาน: {total:,.0f} บาท ({len(sales)} รายการ)"
        + ("" if sales else " เพราะยังไม่มีสินค้าไหนวางขาย"),
        "- กำไรขาดทุนจากการเทรดเงินจริง: ไม่มี โต๊ะนี้ไม่มีช่องทางส่งคำสั่งจริง ตัวเลขทุกตัวข้างบนเป็นเงินจำลอง",
        "",
        "ข้อมูลราคา: Binance (ใช้ส่วนตัวเพื่อวิจัย), US Treasury, Federal Reserve Board, alternative.me · ไม่ใช่คำแนะนำการลงทุน",
        "",
    ]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Daily run of the quant desk (simulation only).")
    ap.add_argument("--state", required=True, help="folder with market.db, paper.db and reports/")
    ap.add_argument("--no-collect", action="store_true")
    args = ap.parse_args(argv)
    state = Path(args.state).expanduser()
    if not args.no_collect:
        collect.main(["--db", str(state / "market.db")])
    raw = collect.connect(state / "market.db")
    day = _shift(dt.datetime.now(dt.UTC).date().isoformat(), -1)
    books, ledger = paper.load_books(REG / "books.json"), paper.connect(state / "paper.db")
    m = load(state / "market.db", day)
    q = "SELECT market, symbol FROM positions UNION SELECT market, symbol FROM orders WHERE status='pending'"
    open_keys = {(r["market"], r["symbol"]) for r in ledger.execute(q)}
    last = ledger.execute("SELECT MIN(d) FROM (SELECT MAX(day) AS d FROM signals GROUP BY book)").fetchone()[0]
    watched = {s for _, s in open_keys} | {x.symbol for x in m.ranked(len(m.days) - 1)[:40]}
    try:
        warnings = check_data(raw, day, sorted(watched), _shift(last, 1) if last else None, open_keys)
    except DataNotReady as exc:
        print(f"not traded: {exc}", file=sys.stderr)
        return 1
    rows, checks = [], {}
    for spec in books:
        try:
            if _shift(spec["start"], -1) <= day:
                paper.advance(ledger, m, spec)
            checks[spec["id"]] = paper.reconcile(ledger, m, spec)
            rows.append(paper.summary(ledger, m, spec))
        except Exception as exc:  # one book must not stop the others; the run still ends as failed
            checks[spec["id"]] = {"ok": False, "problems": [f"{type(exc).__name__}: {exc}"]}
            rows.append({"id": spec["id"], "days": 0})
    view = market_view(raw, m)
    text = report(day, rows, view, checks, warnings)
    out = state / "reports"
    out.mkdir(exist_ok=True)
    (out / f"{day}.md").write_text(text)
    (out / f"{day}.json").write_text(
        json.dumps({"day": day, "books": rows, "checks": checks, "market": view}, indent=1)
    )
    (out / "latest.md").write_text(text)
    print(text)
    return 0 if all(c["ok"] for c in checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
