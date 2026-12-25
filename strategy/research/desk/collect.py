"""Market data collector of the quant desk: public sources only, into one SQLite file.

Research only. No credentials, no account, no order endpoint: every URL below is a public,
unauthenticated market-data address. The database stays on the research machine; the exchange's
terms do not allow handing the data on, so it is never committed or shipped with a product.

What it stores (``market.db``):

* ``bars``     daily OHLC and quote volume, ``market`` = ``spot`` or ``perp``; delisted pairs included
* ``funding``  perpetual funding payments summed per UTC day (``n`` = payments that day)
* ``macro``    daily series: ``TBILL3M`` (US Treasury), ``USDBROAD`` (Federal Reserve Board, H.10), ``USDTHB``
               (ECB reference rate) and ``FNG`` (Crypto Fear and Greed index). FRED carries the first two as
               well, but its terms forbid storing them, so they come from the agencies that make them.
* ``quotes``   one order-book snapshot per run: spread and money within 1 % of the middle price
* ``runs``     one row per collection run with counts and failures

Universe: every ``*USDT`` prefix in the exchange archive (that listing keeps delisted pairs, the
exchange API does not), minus stablecoins, fiat, gold, wrapped copies and leveraged tokens.

    python3 collect.py --db ~/.local/share/quant-desk/market.db            # incremental
    python3 collect.py --db market.db --only macro
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import json
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

DAY_MS = 86_400_000
SPOT = "https://api.binance.com"
PERP = "https://fapi.binance.com"
LISTING = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision"
ARCHIVE = "https://data.binance.vision"
TREASURY = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv"
FED_H10 = "https://www.federalreserve.gov/releases/h10/summary/jrxwtfb_nb.htm"
FX = "https://api.frankfurter.dev/v1"
FNG = "https://api.alternative.me/fng/"
START = "2017-08-01"
CLIENT = {"User-Agent": "quant-desk-research/1.0"}
PARTS = ("spot", "perp", "funding", "macro", "quotes")

_STABLE = (
    "USDC BUSD TUSD USDP PAX USDS USDSB DAI FDUSD UST USTC SUSD GUSD AEUR EURI EUR GBP AUD TRY BRL RUB UAH NGN BIDR "
    "IDRT VAI ZAR BKRW BVND XUSD USD1 BFUSD USDE RLUSD U USDQ USDR EURC PLN RON ARS MXN COP CZK JPY KGST PYUSD"
)
STABLE = set(_STABLE.split())
WRAPPED = {"WBTC", "WBETH", "BETH", "BNSOL", "STETH", "WSTETH", "CBETH", "PAXG", "XAUT", "LDBNB"}
LEVERAGED = re.compile(r"^[A-Z0-9]{2,10}(UP|DOWN|BULL|BEAR)$")
NOT_LEVERAGED = {"JUP", "SYRUP", "SUP", "PUP"}  # real coins whose name ends like a leveraged token


def day_str(ms: int) -> str:
    return dt.datetime.fromtimestamp(ms / 1000, dt.UTC).strftime("%Y-%m-%d")


def day_ms(day: str) -> int:
    return int(dt.datetime.fromisoformat(day).replace(tzinfo=dt.UTC).timestamp() * 1000)


def next_day(day: str) -> str:
    return (dt.date.fromisoformat(day) + dt.timedelta(days=1)).isoformat()


def is_coin(base: str) -> bool:
    """True for a free-floating coin, False for stable, fiat, gold, wrapped and leveraged tickers."""
    if not base.isascii() or base in STABLE or base in WRAPPED:
        return False
    return base in NOT_LEVERAGED or not LEVERAGED.match(base)


class NotServed(Exception):
    """The exchange answered that it does not know this symbol (delisted and purged)."""


def _https_only() -> urllib.request.OpenerDirector:
    """An opener that knows https and nothing else: no file, ftp or plain http, also after a redirect.

    Proxies are left out on purpose: urllib would hand the proxy's password on to wherever a redirect leads.
    """
    opener = urllib.request.OpenerDirector()
    for handler in (
        urllib.request.HTTPSHandler,
        urllib.request.HTTPRedirectHandler,
        urllib.request.HTTPDefaultErrorHandler,
        urllib.request.HTTPErrorProcessor,
        urllib.request.UnknownHandler,
    ):
        opener.add_handler(handler())
    return opener


HTTPS = _https_only()


def http_get(url: str, tries: int = 4, timeout: float = 30.0) -> bytes:
    if not url.startswith("https://"):
        raise ValueError(f"https only: {url!r}")
    for attempt in range(tries):
        try:
            with HTTPS.open(urllib.request.Request(url, headers=CLIENT), timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code in (400, 404):
                raise NotServed(url) from exc
            # 418 is a ban for not backing off: stop at once instead of digging deeper.
            if exc.code == 418 or attempt == tries - 1:
                raise RuntimeError(f"HTTP {exc.code} from {url}") from exc
            time.sleep(float(exc.headers.get("Retry-After") or 2 ** (attempt + 1)))
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            if attempt == tries - 1:
                raise RuntimeError(f"network error for {url}: {exc}") from exc
            time.sleep(2**attempt)
    raise RuntimeError(f"unreachable: {url}")


def get_json(base: str, path: str, **params):
    return json.loads(http_get(f"{base}{path}?{urllib.parse.urlencode(params)}"))


def connect(path: str | Path) -> sqlite3.Connection:
    Path(path).expanduser().parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(Path(path).expanduser(), timeout=60)
    db.executescript(
        """
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS bars (market TEXT, symbol TEXT, day TEXT, open REAL, high REAL, low REAL,
            close REAL, quote_volume REAL, PRIMARY KEY (market, symbol, day)) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS funding (symbol TEXT, day TEXT, rate REAL, n INTEGER,
            PRIMARY KEY (symbol, day)) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS macro (series TEXT, day TEXT, value REAL, PRIMARY KEY (series, day)) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS gone (market TEXT, symbol TEXT, checked TEXT, PRIMARY KEY (market, symbol));
        CREATE TABLE IF NOT EXISTS quotes (at TEXT, symbol TEXT, bid REAL, ask REAL, spread_bps REAL,
            bid_depth REAL, ask_depth REAL, PRIMARY KEY (at, symbol)) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS runs (at TEXT, part TEXT, rows INTEGER, failures TEXT);
        """
    )
    return db


# ------------------------------------------------------------------ parsing (no network, unit tested)


def closed_bars(rows: Iterable[Sequence], now_ms: int) -> list[tuple]:
    """(day, open, high, low, close, quote volume) of daily bars whose close time has passed.

    The archive switched from milliseconds to microseconds in 2025; both are accepted. A bar with a
    non-positive price is dropped: it cannot be a trade.
    """
    out = []
    for r in rows:
        opened, closed = int(r[0]), int(r[6])
        if opened > 10**14:
            opened, closed = opened // 1000, closed // 1000
        o, h, low, c, qv = float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[7])
        if closed < now_ms and min(o, h, low, c) > 0:
            out.append((day_str(opened), o, h, low, c, qv))
    return out


def zip_rows(blob: bytes) -> list[list[str]]:
    """CSV rows of a one-file archive zip, without the header newer files carry."""
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        text = z.read(z.namelist()[0]).decode()
    return [r for r in csv.reader(io.StringIO(text)) if r and r[0].isdigit()]


def funding_by_day(events: Iterable[tuple[int, float]], now_ms: int) -> dict[str, tuple[float, int]]:
    """Sum of the funding payments of each finished UTC day.

    A payment stamped 00:00 settles the eight hours before it, so it belongs to the day that just
    ended: a position closed at that midnight has paid it.
    """
    out: dict[str, tuple[float, int]] = {}
    for ts, rate in events:
        day = day_str(ts - 60_000)
        if day_ms(day) + DAY_MS <= now_ms:
            total, n = out.get(day, (0.0, 0))
            out[day] = (total + rate, n + 1)
    return out


def parse_treasury(text: str) -> list[tuple[str, float]]:
    """(day, percent a year) of the 13-week bill, coupon equivalent. Columns change from year to year."""
    out = []
    for r in csv.DictReader(io.StringIO(text)):
        value = (r.get("13 WEEKS COUPON EQUIVALENT") or "").strip()
        if value and value != "N/A":
            out.append((dt.datetime.strptime(r["Date"], "%m/%d/%Y").date().isoformat(), float(value)))
    return out


def parse_h10(page: str) -> list[tuple[str, float]]:
    """(day, index) of the broad dollar index; holidays are printed as ND and skipped."""
    rows = re.findall(r"<th[^>]*>\s*(\d{1,2}-[A-Z]{3}-\d{2})\s*</th>\s*<td[^>]*>\s*([\d.]+)\s*</td>", page)
    return [(dt.datetime.strptime(d.title(), "%d-%b-%y").date().isoformat(), float(v)) for d, v in rows]


def book_stats(book: dict, band: float = 0.01) -> tuple[float, float, float, float, float]:
    """(best bid, best ask, spread in bps of the middle, bid money, ask money) within ``band`` of the middle.

    The order book is read down to a fixed number of levels, so the money is a lower bound for very liquid pairs.
    """
    bids = [(float(p), float(q)) for p, q in book["bids"]]
    asks = [(float(p), float(q)) for p, q in book["asks"]]
    mid = (bids[0][0] + asks[0][0]) / 2
    return (
        bids[0][0],
        asks[0][0],
        (asks[0][0] - bids[0][0]) / mid * 1e4,
        sum(p * q for p, q in bids if p >= mid * (1 - band)),
        sum(p * q for p, q in asks if p <= mid * (1 + band)),
    )


# ------------------------------------------------------------------ network parts


def listing(prefix: str, get: Callable[[str], bytes] = http_get) -> list[str]:
    """Folder names under an archive prefix (paged)."""
    names, marker = [], ""
    while True:
        q = urllib.parse.urlencode({"delimiter": "/", "prefix": prefix, "marker": marker})
        text = get(f"{LISTING}?{q}").decode()
        names += re.findall(r"<CommonPrefixes><Prefix>([^<]+)</Prefix>", text)
        nxt = re.search(r"<NextMarker>([^<]+)</NextMarker>", text)
        if "<IsTruncated>true" not in text or not nxt:
            return [n.rstrip("/").rsplit("/", 1)[-1] for n in names]
        marker = nxt.group(1)


def archive_months(kind: str, symbol: str) -> list[str]:
    q = urllib.parse.urlencode({"prefix": f"data/{kind}/{symbol}/"})
    text = http_get(f"{LISTING}?{q}").decode()
    return sorted(k for k in re.findall(r"<Key>([^<]+)</Key>", text) if k.endswith(".zip"))


def fetch_bars(market: str, symbol: str, since: str, now_ms: int) -> list[tuple]:
    base, path, limit = (SPOT, "/api/v3/klines", 1000) if market == "spot" else (PERP, "/fapi/v1/klines", 1000)
    cursor, out = day_ms(since), []
    try:
        while cursor < now_ms:
            page = get_json(base, path, symbol=symbol, interval="1d", startTime=cursor, limit=limit)
            out += closed_bars(page, now_ms)
            if len(page) < limit:
                return out
            cursor = int(page[-1][0]) + DAY_MS
        return out
    except NotServed:
        kind = "spot/monthly/klines" if market == "spot" else "futures/um/monthly/klines"
        months = [k for k in archive_months(kind, f"{symbol}/1d") if k[-11:-4] >= since[:7]]
        rows = [r for k in months for r in zip_rows(http_get(f"{ARCHIVE}/{k}"))]
        return [b for b in closed_bars(rows, now_ms) if b[0] >= since]


def fetch_funding(symbol: str, since: str, now_ms: int) -> dict[str, tuple[float, int]]:
    cursor, events = day_ms(since) + 60_000, []
    try:
        while cursor < now_ms:
            page = get_json(PERP, "/fapi/v1/fundingRate", symbol=symbol, startTime=cursor, limit=1000)
            events += [(int(r["fundingTime"]), float(r["fundingRate"])) for r in page]
            if len(page) < 1000:
                break
            cursor = int(page[-1]["fundingTime"]) + 1
    except NotServed:
        events = []
    if not events:  # purged symbol: the API answers [] or an error, the archive still has it
        for k in archive_months("futures/um/monthly/fundingRate", symbol):
            if k[-11:-4] >= since[:7]:
                events += [(int(r[0]), float(r[2])) for r in zip_rows(http_get(f"{ARCHIVE}/{k}"))]
    return {d: v for d, v in funding_by_day(events, now_ms).items() if d >= since}


# ------------------------------------------------------------------ collection


def last_bars(db: sqlite3.Connection, market: str) -> dict[str, str]:
    return dict(db.execute("SELECT symbol, MAX(day) FROM bars WHERE market=? GROUP BY symbol", (market,)))


def _parallel(jobs: Sequence, work: Callable, workers: int) -> Iterable[tuple]:
    def one(job):
        try:
            return job, work(job), None
        except (RuntimeError, NotServed, ValueError, KeyError, zipfile.BadZipFile) as exc:
            return job, None, f"{type(exc).__name__}: {exc}"[:160]

    with ThreadPoolExecutor(workers) as pool:
        yield from pool.map(one, jobs)


def collect_bars(
    db: sqlite3.Connection, market: str, symbols: Sequence[str], now_ms: int, workers: int = 6, trading=frozenset()
):
    """Fetch what is missing. A pair with no new bar for 60 days is left alone unless it is in ``trading`` again."""
    have = last_bars(db, market)
    gone = {s for (s,) in db.execute("SELECT symbol FROM gone WHERE market=?", (market,))} - set(trading)
    yesterday = day_str(now_ms - DAY_MS)
    jobs = [s for s in symbols if s not in gone and have.get(s, "") < yesterday]
    rows, failures = 0, {}
    work = lambda s: fetch_bars(market, s, next_day(have[s]) if s in have else START, now_ms)  # noqa: E731
    for sym, bars, err in _parallel(jobs, work, workers):
        if err:
            failures[sym] = err
            continue
        db.executemany("INSERT OR REPLACE INTO bars VALUES (?,?,?,?,?,?,?,?)", [(market, sym, *b) for b in bars])
        rows += len(bars)
        last = max([b[0] for b in bars] + [have.get(sym, "")])
        if last < day_str(now_ms - 60 * DAY_MS):
            db.execute("INSERT OR REPLACE INTO gone VALUES (?,?,?)", (market, sym, yesterday))
        else:
            db.execute("DELETE FROM gone WHERE market=? AND symbol=?", (market, sym))
        db.commit()
    return rows, failures


def collect_funding(db: sqlite3.Connection, symbols: Sequence[str], now_ms: int, workers: int = 3):
    have = dict(db.execute("SELECT symbol, MAX(day) FROM funding GROUP BY symbol"))
    ends = dict(db.execute("SELECT symbol, MAX(day) FROM bars WHERE market='perp' GROUP BY symbol"))
    # The last week is fetched again each time: a payment that came late completes its day.
    week = day_str(now_ms - 8 * DAY_MS)
    jobs = [s for s in symbols if s in ends and (have.get(s, "") < ends[s] or ends[s] >= week)]
    rows, failures = 0, {}
    work = lambda s: fetch_funding(s, min(next_day(have[s]), week) if s in have else "2019-09-01", now_ms)  # noqa: E731
    for sym, days, err in _parallel(jobs, work, workers):
        if err:
            failures[sym] = err
            continue
        db.executemany(
            "INSERT OR REPLACE INTO funding VALUES (?,?,?,?)", [(sym, d, r, n) for d, (r, n) in days.items()]
        )
        rows += len(days)
        db.commit()
    return rows, failures


def collect_macro(db: sqlite3.Connection, now_ms: int):
    today, rows, failures = day_str(now_ms), 0, {}

    def usd_thb():
        body = json.loads(http_get(f"{FX}/{START}..{today}?base=USD&symbols=THB"))
        return [(d, float(v["THB"])) for d, v in body["rates"].items()]

    def fear_greed():
        body = json.loads(http_get(f"{FNG}?limit=0&format=json"))
        return [(day_str(int(r["timestamp"]) * 1000), float(r["value"])) for r in body["data"]]

    def bills():
        # Whole history on the first run, the running and the last year afterwards.
        this = int(today[:4])
        seen = db.execute("SELECT 1 FROM macro WHERE series='TBILL3M' LIMIT 1").fetchone()
        out = []
        for year in range(this - 1 if seen else int(START[:4]), this + 1):
            q = f"type=daily_treasury_bill_rates&field_tdr_date_value={year}&page&_format=csv"
            out += parse_treasury(http_get(f"{TREASURY}/{year}/all?{q}").decode())
            time.sleep(1)
        return out

    def dollar():
        return [x for x in parse_h10(http_get(FED_H10).decode()) if x[0] >= START]

    parts: dict[str, Callable] = {"TBILL3M": bills, "USDBROAD": dollar, "USDTHB": usd_thb, "FNG": fear_greed}
    for name, work in parts.items():
        try:
            data = work()
            if not data:
                raise ValueError("no rows: the page format may have changed")
        except (RuntimeError, NotServed, ValueError, KeyError) as exc:
            failures[name] = f"{type(exc).__name__}: {exc}"[:160]
            continue
        db.executemany("INSERT OR REPLACE INTO macro VALUES (?,?,?)", [(name, d, v) for d, v in data])
        rows += len(data)
        db.commit()
    return rows, failures


def collect_quotes(db: sqlite3.Connection, now_ms: int, top: int = 20):
    """Order-book snapshot of the most traded pairs, to check the slippage the backtests assume."""
    day = db.execute("SELECT MAX(day) FROM bars WHERE market='spot'").fetchone()[0]
    q = "SELECT symbol FROM bars WHERE market='spot' AND day=? ORDER BY quote_volume DESC LIMIT ?"
    symbols = [s for (s,) in db.execute(q, (day, top))]
    at = dt.datetime.fromtimestamp(now_ms / 1000, dt.UTC).strftime("%Y-%m-%dT%H:%MZ")
    rows, failures = 0, {}
    for sym, got, err in _parallel(
        symbols, lambda s: book_stats(get_json(SPOT, "/api/v3/depth", symbol=s, limit=1000)), 2
    ):
        if err:
            failures[sym] = err
            continue
        db.execute("INSERT OR REPLACE INTO quotes VALUES (?,?,?,?,?,?,?)", (at, sym, *got))
        rows += 1
    db.commit()
    return rows, failures


def pairs(names: Iterable[str]) -> list[str]:
    return sorted({n for n in names if n.endswith("USDT") and is_coin(n[:-4])})


def trading_now(market: str) -> list[str]:
    """Pairs open for trading today. The monthly archive lags: a new listing is not in it yet."""
    if market == "spot":
        rows = get_json(SPOT, "/api/v3/exchangeInfo", permissions="SPOT")["symbols"]
    else:
        rows = [s for s in get_json(PERP, "/fapi/v1/exchangeInfo")["symbols"] if s["contractType"] == "PERPETUAL"]
    return pairs(s["symbol"] for s in rows if s["status"] == "TRADING")


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Collect public market data for the quant desk (read-only).")
    ap.add_argument("--db", required=True)
    ap.add_argument("--only", choices=PARTS)
    args = ap.parse_args(argv)
    db, now_ms, bad = connect(args.db), int(time.time() * 1000), 0
    for part in PARTS:
        if args.only and part != args.only:
            continue
        began = time.time()
        if part == "macro":
            rows, failures = collect_macro(db, now_ms)
        elif part == "quotes":
            rows, failures = collect_quotes(db, now_ms)
        elif part == "spot":
            now = trading_now("spot")
            names = pairs(listing("data/spot/monthly/klines/") + now)
            rows, failures = collect_bars(db, "spot", names, now_ms, trading=now)
        else:
            # All of them: choosing by later volume would let the future into the universe of S04.
            spot = [s for (s,) in db.execute("SELECT DISTINCT symbol FROM bars WHERE market='spot' ORDER BY 1")]
            now = trading_now("perp")
            perps = {*listing("data/futures/um/monthly/klines/"), *now}
            symbols = [s for s in spot if s in perps]
            rows, failures = (
                collect_bars(db, "perp", symbols, now_ms, 3, now)
                if part == "perp"
                else collect_funding(db, symbols, now_ms)
            )
        db.execute("INSERT INTO runs VALUES (?,?,?,?)", (day_str(now_ms), part, rows, json.dumps(failures)))
        db.commit()
        print(f"{part}: {rows} rows, {len(failures)} failures, {time.time() - began:.0f}s")
        for sym, err in list(failures.items())[:5]:
            print(f"  {sym}: {err}", file=sys.stderr)
        bad += len(failures) > 25  # a few purged pairs are normal, a broken source is not
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
