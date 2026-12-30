"""
Polymarket Paper Trading Bot — Multi-Signal Alpha Engine.

Scans prediction markets for multiple alpha signals:
1. Mispricing: Yes+No deviation > threshold (arbitrage edge)
2. Momentum: Price trending toward 1.0 (likely winner, ride the trend)
3. Time-decay: Near resolution with high confidence (safe bets)
4. Extreme value: Cheap YES/NO with real probability (asymmetric payoff)
5. Volume spike: Sudden volume increase (smart money moving)
6. Cross-market: Crypto/stock moves predicting Polymarket outcomes

Strategy:
- Score each market across all signals
- Enter positions on highest-confidence opportunities
- Track P&L as prices move
- Auto-resolve when markets close

Author: BookFinance Strategy Module
"""
import asyncio
import json
import logging
import os
import time
import uuid
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import httpx

logger = logging.getLogger("poly_bot")

# ── Configuration ──────────────────────────────────────────────────────────────

GAMMA_API = "https://gamma-api.polymarket.com"
CLOB_API = "https://clob.polymarket.com"

# Paper trading defaults — tuned for alpha
DEFAULT_SCAN_INTERVAL = 120  # 2 minutes (faster = catch moves quicker)
DEFAULT_MAX_POSITIONS = 8  # conservative cap used by the readiness monitor
DEFAULT_POSITION_SIZE_USDC = 5.0  # $5 per position (paper)
DEFAULT_MIN_DEVIATION = 0.002  # 0.2% mispricing threshold (Polymarket is efficient)
DEFAULT_MIN_LIQUIDITY = 200  # min $200 liquidity (was $500)
DEFAULT_MIN_VOLUME = 500  # min $500 volume (was $1000)

# Kelly criterion for position sizing
KELLY_FRACTION = 0.25  # quarter-Kelly (conservative)
DEFAULT_BANKROLL_USDC = 100.0  # starting paper bankroll
# Append-only JSONL journal of trades and kill-switch events (post-mortem
# 2026-11-29): survives a lost Redis state, so a halt can be replayed.
DEFAULT_JOURNAL_PATH = "data/poly_paper_journal.jsonl"
MAX_KILL_EVENTS = 20
MIN_BANKROLL_USDC = 10.0  # minimum bankroll before we stop trading

# Alpha signal weights (confidence scoring)
SIGNAL_WEIGHTS = {
    "mispricing": 0.15,
    "momentum": 0.15,
    "time_decay": 0.15,
    "extreme_value": 0.08,
    "volume_spike": 0.10,
    "cross_market": 0.10,
    "news_sentiment": 0.12,
    "liquidity_alpha": 0.15,
}

# Signal types disabled by default after evidence review.
# Override with POLY_DISABLED_SIGNALS="" to enable all, or a comma-separated list.
DISABLED_SIGNAL_TYPES = {
    sig.strip()
    for sig in os.getenv("POLY_DISABLED_SIGNALS", "momentum").split(",")
    if sig.strip()
}

# Max positions per signal type (diversity cap)
MAX_POSITIONS_PER_SIGNAL = 4

# Minimum confidence to enter a position
MIN_ENTRY_CONFIDENCE = 0.55  # raised from 0.40 — stricter entry while tuning

# Low-liquidity threshold for signal filtering
# liquidity_alpha and extreme_value signals are disabled for markets below this liquidity
LOW_LIQUIDITY_THRESHOLD = 500  # $500 — below this, those signals are suppressed

# Exit logic
TAKE_PROFIT_PCT = 0.20  # 20% gain → close
STOP_LOSS_PCT = -0.15  # 15% loss → close
MAX_HOLD_DAYS = 14  # force close after 14 days if no edge
MIN_EDGE_PCT = 0.05  # min 5% max possible gain to enter (prevents dead positions)

# ── Real Trading Readiness Layer ──────────────────────────────────────────────
# Kill switch thresholds (env-overridable)
DAILY_LOSS_LIMIT_USDC = float(os.getenv("POLY_DAILY_LOSS_LIMIT", "5.0"))  # -$5/day = ~5% of bankroll
MAX_DRAWDOWN_PCT = float(os.getenv("POLY_MAX_DRAWDOWN", "0.05"))  # 5% from peak
MAX_CONSECUTIVE_LOSSES = int(os.getenv("POLY_MAX_CONSEC_LOSSES", "3"))  # stop after 3 losses in a row
API_FAILURE_HALT_THRESHOLD = 3  # halt after 3 consecutive API failures

# Dry-run mode: log trades without executing
DRY_RUN_MODE = os.getenv("POLY_DRY_RUN", "false").lower() == "true"

# Market allowlist: only trade events matching these categories/keywords
# Empty = allow all (set via POLY_MARKET_ALLOWLIST env as comma-separated keywords)
_MARKET_ALLOWLIST_RAW = os.getenv("POLY_MARKET_ALLOWLIST", "")
MARKET_ALLOWLIST: List[str] = [kw.strip().lower() for kw in _MARKET_ALLOWLIST_RAW.split(",") if kw.strip()] if _MARKET_ALLOWLIST_RAW else []

# Blocked categories: never trade these even if they pass other filters
_MARKET_BLOCKLIST_RAW = os.getenv("POLY_MARKET_BLOCKLIST", "politics,sports,entertainment,celebrities")
MARKET_BLOCKLIST: List[str] = [kw.strip().lower() for kw in _MARKET_BLOCKLIST_RAW.split(",") if kw.strip()]

# News RSS feeds for sentiment signal
NEWS_FEEDS = [
    "https://feeds.bbci.co.uk/news/world/rss.xml",
    "https://rss.nytimes.com/services/xml/rss/nyt/World.xml",
    "https://feeds.reuters.com/reuters/worldNews",
    "https://feeds.bbci.co.uk/news/politics/rss.xml",
    "https://rss.nytimes.com/services/xml/rss/nyt/Politics.xml",
    "https://www.coindesk.com/arc/outboundfeeds/rss/",
    "https://cointelegraph.com/rss",
]


@dataclass
class PaperPosition:
    """Simulated position in a prediction market."""
    position_id: str
    market_id: str
    question: str
    side: str  # "YES" or "NO"
    entry_price: float
    current_price: float
    size_usdc: float
    shares: float  # size_usdc / entry_price
    entry_time: float
    last_update_time: float
    event_title: str = ""
    end_date: Optional[str] = None
    resolved: bool = False
    pnl: float = 0.0
    pnl_pct: float = 0.0
    signals: List[str] = field(default_factory=list)  # which signals triggered
    confidence: float = 0.0

    def to_dict(self) -> Dict:
        return {
            "position_id": self.position_id,
            "market_id": self.market_id,
            "question": self.question,
            "side": self.side,
            "entry_price": self.entry_price,
            "current_price": self.current_price,
            "size_usdc": self.size_usdc,
            "shares": self.shares,
            "entry_time": self.entry_time,
            "last_update_time": self.last_update_time,
            "event_title": self.event_title,
            "end_date": self.end_date,
            "resolved": self.resolved,
            "pnl": round(self.pnl, 4),
            "pnl_pct": round(self.pnl_pct, 4),
            "signals": self.signals,
            "confidence": round(self.confidence, 3),
        }

    @classmethod
    def from_dict(cls, data: Dict) -> "PaperPosition":
        fields = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        # Legacy state marked closed positions with status only; treat them as
        # resolved, like the API reader, so equity does not count them twice.
        if "resolved" not in data and data.get("status") in ("resolved", "closed"):
            fields["resolved"] = True
        return cls(**fields)


@dataclass
class PaperTrade:
    """Record of a paper trade execution."""
    trade_id: str
    position_id: str
    market_id: str
    question: str
    side: str
    action: str  # "OPEN" or "CLOSE"
    price: float
    size_usdc: float
    shares: float
    pnl: float
    timestamp: float
    signals: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict:
        return {
            "trade_id": self.trade_id,
            "position_id": self.position_id,
            "market_id": self.market_id,
            "question": self.question,
            "side": self.side,
            "action": self.action,
            "price": self.price,
            "size_usdc": self.size_usdc,
            "shares": self.shares,
            "pnl": round(self.pnl, 4),
            "timestamp": self.timestamp,
            "signals": self.signals,
        }


@dataclass
class AlphaSignal:
    """A detected alpha signal for a market."""
    signal_type: str
    market_id: str
    question: str
    side: str  # "YES" or "NO"
    confidence: float  # 0-1
    price: float
    reason: str
    metadata: Dict = field(default_factory=dict)

    def to_dict(self) -> Dict:
        return {
            "signal_type": self.signal_type,
            "market_id": self.market_id,
            "question": self.question,
            "side": self.side,
            "confidence": round(self.confidence, 3),
            "price": self.price,
            "reason": self.reason,
            "metadata": self.metadata,
        }


class PolymarketPaperBot:
    """
    Multi-signal alpha engine for Polymarket prediction markets.
    Scores markets across 6 signal dimensions and trades highest-confidence opportunities.
    """

    def __init__(self):
        self.scan_interval = int(os.getenv("POLY_SCAN_INTERVAL", str(DEFAULT_SCAN_INTERVAL)))
        self.max_positions = int(os.getenv("POLY_MAX_POSITIONS", str(DEFAULT_MAX_POSITIONS)))
        self.position_size = float(os.getenv("POLY_POSITION_SIZE", str(DEFAULT_POSITION_SIZE_USDC)))
        self.min_deviation = float(os.getenv("POLY_MIN_DEVIATION", str(DEFAULT_MIN_DEVIATION)))
        self.min_liquidity = float(os.getenv("POLY_MIN_LIQUIDITY", str(DEFAULT_MIN_LIQUIDITY)))
        self.min_volume = float(os.getenv("POLY_MIN_VOLUME", str(DEFAULT_MIN_VOLUME)))

        self._running = False
        self._task: Optional[asyncio.Task] = None
        self._redis = None

        # State
        self.positions: Dict[str, PaperPosition] = {}
        self.trades: List[PaperTrade] = []
        self.total_pnl: float = 0.0
        self.total_trades: int = 0
        self.winning_trades: int = 0
        self.scan_count: int = 0
        self.last_scan_time: float = 0.0
        self.start_time: float = 0.0
        self.opportunities_found: int = 0

        # Bankroll tracking (Kelly criterion)
        self.bankroll: float = float(os.getenv("POLY_BANKROLL", str(DEFAULT_BANKROLL_USDC)))
        self.peak_bankroll: float = self.bankroll
        # Drawdown is measured on mark-to-market equity (cash + open
        # positions at market); peak_bankroll stays as the cash peak.
        self.peak_equity: float = self.bankroll

        # Alpha signals feed (recent signals for dashboard)
        self.recent_signals: List[AlphaSignal] = []
        self.max_signals = 500  # increased to capture all signal types

        # Per-signal-type PnL tracking (for tuning analysis)
        self.signal_pnl: Dict[str, float] = {sig: 0.0 for sig in SIGNAL_WEIGHTS}
        self.signal_trade_count: Dict[str, int] = {sig: 0 for sig in SIGNAL_WEIGHTS}
        self.signal_win_count: Dict[str, int] = {sig: 0 for sig in SIGNAL_WEIGHTS}
        self.disabled_signal_types = set(DISABLED_SIGNAL_TYPES)

        # Price history for momentum detection (market_id -> [(timestamp, yes_price)])
        self.price_history: Dict[str, List[Tuple[float, float]]] = {}
        self.max_history = 50  # keep last 50 price points per market

        # Volume history for spike detection (market_id -> [volumes])
        self.volume_history: Dict[str, List[float]] = {}
        # Volume delta history for spike detection (market_id -> [deltas])
        self.volume_delta_history: Dict[str, List[float]] = {}

        # Notifications
        self.notifications: List[Dict] = []
        self.journal_path: str = os.getenv("POLY_JOURNAL_PATH", DEFAULT_JOURNAL_PATH)
        # Full context of each kill-switch trigger (rule, cash, equity, open
        # positions, recent trades): the evidence a post-mortem needs.
        self.kill_events: List[Dict] = []
        self.max_notifications = 50

        # Cross-market data cache (updated externally or via scan)
        self._crypto_snapshot: Dict[str, float] = {}  # symbol -> change_pct

        # News headlines cache
        self._news_headlines: List[str] = []
        self._news_last_fetch: float = 0.0
        self._news_fetch_interval: float = 600  # fetch news every 10 min

        # ── Kill switch state ──
        self._kill_switch_active: bool = False
        self._kill_reason: str = ""
        self._daily_pnl: float = 0.0
        self._daily_pnl_date: str = ""  # YYYY-MM-DD
        self._consecutive_losses: int = 0
        self._api_failure_count: int = 0

        # ── Dry-run tracking ──
        self.dry_run_trades: List[Dict] = []  # logged "would-trade" entries

        # ── Market allowlist/blocklist ──
        self._market_allowlist: List[str] = MARKET_ALLOWLIST
        self._market_blocklist: List[str] = MARKET_BLOCKLIST

        # ── Per-market loss cooldown: market_id -> timestamp of loss close ──
        # Prevents re-entry into the same market for 48h after a stop-loss
        self._market_loss_cooldown: Dict[str, float] = {}
        self._loss_cooldown_seconds: float = 48 * 3600

    def set_redis(self, redis):
        """Set Redis connection for state persistence."""
        self._redis = redis

    async def start(self):
        """Start the paper trading bot."""
        if self._running:
            logger.warning("PolymarketPaperBot already running")
            return

        self._running = True
        self.start_time = time.time()
        logger.info(
            "Starting Polymarket Alpha Engine: interval=%ds max_pos=%d size=$%.2f signals=%d disabled=%s",
            self.scan_interval, self.max_positions, self.position_size,
            len(SIGNAL_WEIGHTS), sorted(self.disabled_signal_types),
        )
        logger.info(
            "Kill switch: daily_loss=$%.2f max_dd=%.0f%% max_consec_losses=%d dry_run=%s",
            DAILY_LOSS_LIMIT_USDC, MAX_DRAWDOWN_PCT * 100, MAX_CONSECUTIVE_LOSSES,
            DRY_RUN_MODE,
        )
        if self._market_allowlist:
            logger.info("Market allowlist: %s", self._market_allowlist)
        if self._market_blocklist:
            logger.info("Market blocklist: %s", self._market_blocklist)

        await self._restore_state()
        await self._save_state()
        self._task = asyncio.create_task(self._scan_loop())

    async def stop(self):
        """Stop the paper trading bot."""
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        logger.info("Polymarket Alpha Engine stopped")

    async def _scan_loop(self):
        """Main scan loop."""
        while self._running:
            try:
                await self._scan_and_trade()
                self.scan_count += 1
                self.last_scan_time = time.time()
                await self._save_state()
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("Polymarket scan error: %s", e, exc_info=True)

            await asyncio.sleep(self.scan_interval)

    async def _scan_and_trade(self):
        """Single scan cycle: multi-signal alpha detection."""
        # ── Kill switch check ──
        if self._kill_switch_active:
            logger.warning("KILL SWITCH ACTIVE: %s — not trading", self._kill_reason)
            return

        # ── Daily PnL reset ──
        from datetime import datetime, timezone
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if today != self._daily_pnl_date:
            if self._daily_pnl < 0:
                logger.info("Daily PnL reset: yesterday=$%.2f", self._daily_pnl)
            self._daily_pnl = 0.0
            self._daily_pnl_date = today

        logger.info("Alpha scan #%d started", self.scan_count + 1)

        # Fetch active events, plus any held market the active list no longer
        # carries (e.g. it closed), so every position can be valued / resolved.
        events = await self._fetch_events()
        # Held markets the active list no longer carries are priced and
        # resolved, but kept out of the entry filter and signal search.
        held_events = await self._fetch_held_markets(events) if events else []
        if not events:
            self._api_failure_count += 1
            if self._api_failure_count >= API_FAILURE_HALT_THRESHOLD:
                self._trigger_kill_switch(f"API failures: {self._api_failure_count} consecutive", rule="api_failures")
            logger.info("No events fetched (api_failures=%d), skipping scan", self._api_failure_count)
            return
        self._api_failure_count = 0  # reset on success

        # ── Market filtering: blocklist + allowlist ──
        events = self._filter_events(events)

        # Fetch cross-market data (crypto moves)
        await self._fetch_crypto_snapshot()

        # Fetch news headlines for sentiment signal
        await self._fetch_news_headlines()

        # Analyze each market with multi-signal engine
        all_signals: List[AlphaSignal] = []
        
        # Diagnostic: track dormant signal metrics (run on scan #40 to see actual values)
        diagnostic_scan = (self.scan_count + 1) == 40
        diagnostic_stats = {
            "max_deviation": 0.0,
            "max_price_move": 0.0,
            "max_vol_delta_ratio": 0.0,
            "crypto_keyword_matches": 0,
            "vol_delta_markets": 0,
            "vol_delta_total": 0,
        } if diagnostic_scan else None

        for event in events:
            for market in event.get("markets", []):
                signals = self._analyze_all_signals(market, event)
                if signals:
                    all_signals.extend(signals)
                
                # Diagnostic: collect metrics for dormant signals
                if diagnostic_scan:
                    outcome_prices = market.get("outcomePrices", "[]")
                    if isinstance(outcome_prices, str):
                        try:
                            outcome_prices = json.loads(outcome_prices)
                        except Exception:
                            continue
                    if len(outcome_prices) >= 2:
                        yes_price = float(outcome_prices[0])
                        no_price = float(outcome_prices[1])
                        total = yes_price + no_price
                        dev = abs(total - 1.0)
                        diagnostic_stats["max_deviation"] = max(diagnostic_stats["max_deviation"], dev)
                        
                        mid = market.get("conditionId", "")
                        history = self.price_history.get(mid, [])
                        if len(history) >= 2:
                            recent = [p for _, p in history[-5:]]
                            if len(recent) >= 2:
                                move = abs(recent[-1] - recent[0])
                                diagnostic_stats["max_price_move"] = max(diagnostic_stats["max_price_move"], move)
                        
                        vol_deltas = self.volume_delta_history.get(mid, [])
                        if vol_deltas:
                            diagnostic_stats["vol_delta_markets"] += 1
                            diagnostic_stats["vol_delta_total"] += len(vol_deltas)
                        if len(vol_deltas) >= 2:
                            avg_delta = sum(vol_deltas[-5:]) / len(vol_deltas[-5:])
                            latest_delta = vol_deltas[-1]
                            if avg_delta > 0:
                                ratio = latest_delta / avg_delta
                                diagnostic_stats["max_vol_delta_ratio"] = max(diagnostic_stats["max_vol_delta_ratio"], ratio)
                        
                        # Check crypto keyword match
                        if self._crypto_snapshot:
                            question = market.get("question", "").lower()
                            event_title = event.get("title", "").lower()
                            text = f"{question} {event_title}"
                            words = set(text.split())
                            import re
                            words = {re.sub(r'[^a-z0-9]', '', w) for w in words}
                            crypto_kw = {"bitcoin", "btc", "crypto", "ethereum", "eth", "solana", "sol", "xrp", "ripple", "binance", "bnb", "dogecoin", "doge", "blockchain", "web3", "token", "mining", "defi", "nft"}
                            if any(kw in words for kw in crypto_kw):
                                diagnostic_stats["crypto_keyword_matches"] += 1
        
        if diagnostic_scan and diagnostic_stats:
            logger.info("=== DIAGNOSTIC SCAN #40 ===")
            logger.info("Max mispricing deviation: %.4f (threshold: %.4f)", diagnostic_stats["max_deviation"], self.min_deviation)
            logger.info("Max price move in history: %.4f (threshold: 0.005)", diagnostic_stats["max_price_move"])
            logger.info("Volume delta markets: %d, total deltas: %d, max ratio: %.2f (threshold: 1.5)",
                        diagnostic_stats["vol_delta_markets"], diagnostic_stats["vol_delta_total"],
                        diagnostic_stats["max_vol_delta_ratio"])
            logger.info("Crypto keyword matches: %d (crypto tracking: %s)", diagnostic_stats["crypto_keyword_matches"], "yes" if self._crypto_snapshot else "no")
            logger.info("Crypto snapshot: %s", {k: round(v, 2) for k, v in self._crypto_snapshot.items()} if self._crypto_snapshot else "EMPTY")

        # Record recent signals
        self.recent_signals = all_signals[:self.max_signals]

        # Score and rank opportunities
        scored = self._score_opportunities(all_signals)

        # Enter positions on top opportunities (with signal diversity cap)
        entered = 0
        signal_type_counts = {}
        for pos in self.positions.values():
            if not pos.resolved:
                for sig in pos.signals:
                    signal_type_counts[sig] = signal_type_counts.get(sig, 0) + 1

        # Debug: show top scored confidence values
        if scored:
            top3 = scored[:3]
            for t in top3:
                logger.info(
                    "Top opp: %s/%s conf=%.4f signals=%s price=%.3f",
                    t["side"], t["market_id"][:30], t["confidence"],
                    t["signals"], t["price"],
                )
            passing = [o for o in scored if o["confidence"] >= MIN_ENTRY_CONFIDENCE]
            logger.info(
                "Entry filter: %d/%d opps pass confidence >= %.2f (top=%.4f)",
                len(passing), len(scored), MIN_ENTRY_CONFIDENCE,
                scored[0]["confidence"] if scored else 0,
            )

        # Update existing positions with latest prices & check exits FIRST
        # so freed slots are available for new entries
        await self._update_positions(events + held_events)

        for opp in scored:
            # The price update above can trip the kill switch (drawdown on
            # open positions): never open a position after it.
            if self._kill_switch_active:
                break
            if getattr(self, "_unpriced_positions", 0):
                logger.warning(
                    "%d held position(s) have no price in this scan: no new entries until they are valued",
                    self._unpriced_positions,
                )
                break
            if opp["confidence"] >= MIN_ENTRY_CONFIDENCE:
                # Check diversity cap: don't over-concentrate on one signal type
                primary_signal = opp["signals"][0] if opp["signals"] else "unknown"
                if signal_type_counts.get(primary_signal, 0) >= MAX_POSITIONS_PER_SIGNAL:
                    continue  # skip — already have enough of this signal type
                success = await self._maybe_enter(opp, events)
                if success:
                    entered += 1
                    signal_type_counts[primary_signal] = signal_type_counts.get(primary_signal, 0) + 1

        # Update price/volume history
        self._update_history(events)

        self.opportunities_found += len(scored)

        logger.info(
            "Alpha scan #%d: events=%d signals=%d opportunities=%d entered=%d pnl=$%.4f",
            self.scan_count + 1, len(events), len(all_signals),
            len(scored), entered, self.total_pnl,
        )
        
        # Debug logging: signal confidence distribution every 5 scans
        if (self.scan_count + 1) % 5 == 0 and all_signals:
            from collections import defaultdict
            sig_stats = defaultdict(lambda: {"count": 0, "min_conf": 1.0, "max_conf": 0.0, "sum_conf": 0.0})
            for sig in all_signals:
                stats = sig_stats[sig.signal_type]
                stats["count"] += 1
                stats["min_conf"] = min(stats["min_conf"], sig.confidence)
                stats["max_conf"] = max(stats["max_conf"], sig.confidence)
                stats["sum_conf"] += sig.confidence
            for sig_type, stats in sorted(sig_stats.items()):
                avg_conf = stats["sum_conf"] / stats["count"] if stats["count"] > 0 else 0
                logger.info(
                    "Signal debug #%d: %s count=%d conf_min=%.3f conf_max=%.3f conf_avg=%.3f",
                    self.scan_count + 1, sig_type, stats["count"],
                    stats["min_conf"], stats["max_conf"], avg_conf,
                )
            # Volume delta accumulation stats
            vd_counts = [len(v) for v in self.volume_delta_history.values() if v]
            logger.info(
                "Volume delta #%d: markets_with_deltas=%d total_deltas=%d max_deltas_per_market=%d",
                self.scan_count + 1, len(vd_counts), sum(vd_counts),
                max(vd_counts) if vd_counts else 0,
            )

    def _analyze_all_signals(self, market: Dict, event: Dict) -> List[AlphaSignal]:
        """Run all signal detectors on a market."""
        signals = []

        # Parse prices
        outcome_prices = market.get("outcomePrices", "[]")
        if isinstance(outcome_prices, str):
            try:
                outcome_prices = json.loads(outcome_prices)
            except Exception:
                return []

        if len(outcome_prices) < 2:
            return []

        yes_price = float(outcome_prices[0])
        no_price = float(outcome_prices[1])
        total = yes_price + no_price
        volume = float(market.get("volume", 0) or 0)
        liquidity = float(market.get("liquidity", 0) or 0)
        market_id = market.get("conditionId", "")
        question = market.get("question", "")
        end_date = market.get("endDate", "")

        if total == 0:
            return []

        # Skip very low liquidity/volume markets
        if volume < self.min_volume * 0.5 or liquidity < self.min_liquidity * 0.5:
            return []

        # Signal 1: Mispricing (Yes + No != 1.0)
        deviation = abs(total - 1.0)
        if deviation >= self.min_deviation:
            side = "YES" if yes_price <= no_price else "NO"
            entry_price = yes_price if side == "YES" else no_price
            conf = min(deviation * 200, 1.0)  # 0.2% dev = 0.40 conf, 0.5% = 1.0
            signals.append(AlphaSignal(
                signal_type="mispricing",
                market_id=market_id,
                question=question,
                side=side,
                confidence=conf,
                price=entry_price,
                reason=f"Yes+No={total:.4f} (dev={deviation:.2%}). Buy {side} @ {entry_price:.3f}",
                metadata={"deviation": deviation, "total": total, "yes_price": yes_price, "no_price": no_price},
            ))
        elif deviation > 0.001:  # Log near-misses for debugging
            logger.debug(f"Mispricing near-miss: dev={deviation:.4f} < {self.min_deviation} for {question[:40]}")

        # Signal 2: Momentum — requires sustained trend across 5+ data points and >2% move
        history = self.price_history.get(market_id, [])
        if len(history) >= 5:
            recent_prices = [p for _, p in history[-5:]]
            trend_yes = recent_prices[-1] - recent_prices[0]
            # Require monotonic trend: all steps must move in the same direction
            steps = [recent_prices[i+1] - recent_prices[i] for i in range(len(recent_prices)-1)]
            monotonic = all(s > 0 for s in steps) or all(s < 0 for s in steps)
            if monotonic and abs(trend_yes) > 0.02:  # >2% sustained move
                if trend_yes > 0 and yes_price > 0.40:
                    conf = min(abs(trend_yes) * 25, 0.80)  # 2% = 0.50, 4% = 0.80
                    signals.append(AlphaSignal(
                        signal_type="momentum",
                        market_id=market_id,
                        question=question,
                        side="YES",
                        confidence=conf,
                        price=yes_price,
                        reason=f"YES momentum: {recent_prices[0]:.3f} → {yes_price:.3f} (+{trend_yes:.1%}, monotonic)",
                        metadata={"trend": trend_yes, "history_len": len(history)},
                    ))
                elif trend_yes < 0 and no_price > 0.40:
                    conf = min(abs(trend_yes) * 25, 0.80)
                    signals.append(AlphaSignal(
                        signal_type="momentum",
                        market_id=market_id,
                        question=question,
                        side="NO",
                        confidence=conf,
                        price=no_price,
                        reason=f"NO momentum: YES dropping {trend_yes:.1%} monotonically, NO rising",
                        metadata={"trend": trend_yes, "history_len": len(history)},
                    ))

        # Signal 3: Time-decay (near resolution with high confidence price)
        if end_date and yes_price > 0:
            try:
                from datetime import datetime, timezone
                end_dt = datetime.fromisoformat(end_date.replace("Z", "+00:00"))
                now = datetime.now(end_dt.tzinfo) if end_dt.tzinfo else datetime.now(timezone.utc).replace(tzinfo=None)
                days_to_end = (end_dt - now).total_seconds() / 86400

                if 0 < days_to_end < 7:  # within 7 days of resolution
                    if yes_price > 0.85 or yes_price < 0.15:
                        # High confidence near resolution — likely to resolve in favor
                        side = "YES" if yes_price > 0.85 else "NO"
                        entry_price = yes_price if side == "YES" else no_price
                        # Closer to resolution + higher confidence = higher signal
                        time_factor = max(0.3, 1.0 - days_to_end / 7)
                        price_factor = abs(entry_price - 0.5) * 4  # 0.85 → 0.14, 0.95 → 0.18
                        conf = min(time_factor * price_factor * 3, 0.95)
                        signals.append(AlphaSignal(
                            signal_type="time_decay",
                            market_id=market_id,
                            question=question,
                            side=side,
                            confidence=conf,
                            price=entry_price,
                            reason=f"Resolves in {days_to_end:.1f}d. {side} @ {entry_price:.3f} likely to win.",
                            metadata={"days_to_end": days_to_end, "end_date": end_date},
                        ))
            except Exception:
                pass

        # Signal 4: Extreme value (cheap side with REAL probability — not lottery tickets)
        # FILTER: Skip for low-liquidity markets (poor price discovery)
        if liquidity >= LOW_LIQUIDITY_THRESHOLD:
            if 0.03 < yes_price < 0.20 and volume > self.min_volume * 2:
                # YES is cheap but has significant volume = market sees real chance
                # Quality filter: higher volume = more confident signal
                vol_quality = min(volume / 10000, 1.0)  # $10k+ vol = full quality
                conf = min((0.20 - yes_price) * 3 * vol_quality, 0.65)
                if conf > 0.20:
                    signals.append(AlphaSignal(
                        signal_type="extreme_value",
                        market_id=market_id,
                        question=question,
                        side="YES",
                        confidence=conf,
                        price=yes_price,
                        reason=f"Value: YES @ {yes_price:.3f} (potential {1/yes_price:.1f}x). Vol=${volume:.0f} quality={vol_quality:.0%}",
                        metadata={"upside": 1 / yes_price if yes_price > 0 else 0, "vol_quality": vol_quality},
                    ))
            if 0.03 < no_price < 0.20 and volume > self.min_volume * 2:
                vol_quality = min(volume / 10000, 1.0)
                conf = min((0.20 - no_price) * 3 * vol_quality, 0.65)
                if conf > 0.20:
                    signals.append(AlphaSignal(
                        signal_type="extreme_value",
                        market_id=market_id,
                        question=question,
                        side="NO",
                        confidence=conf,
                        price=no_price,
                        reason=f"Value: NO @ {no_price:.3f} (potential {1/no_price:.1f}x). Vol=${volume:.0f} quality={vol_quality:.0%}",
                        metadata={"upside": 1 / no_price if no_price > 0 else 0, "vol_quality": vol_quality},
                    ))

        # Signal 5: Volume spike (sudden increase in volume rate = smart money)
        # Use volume deltas (rate of change) instead of cumulative volume
        vol_deltas = self.volume_delta_history.get(market_id, [])
        if len(vol_deltas) >= 2:
            avg_delta = sum(vol_deltas[-5:]) / len(vol_deltas[-5:])
            latest_delta = vol_deltas[-1]
            if avg_delta > 0 and latest_delta > avg_delta * 1.5:
                spike_ratio = latest_delta / avg_delta
                conf = min((spike_ratio - 1.0) * 2.0, 0.8)  # 1.5x = 0.50, 2x = 0.80
                # Buy the side that's favored by price
                side = "YES" if yes_price > 0.5 else "NO"
                entry_price = yes_price if side == "YES" else no_price
                signals.append(AlphaSignal(
                    signal_type="volume_spike",
                    market_id=market_id,
                    question=question,
                    side=side,
                    confidence=conf,
                    price=entry_price,
                    reason=f"Volume spike: delta ${latest_delta:.0f} vs avg ${avg_delta:.0f} ({spike_ratio:.1f}x). Smart money on {side}.",
                    metadata={"latest_delta": latest_delta, "avg_delta": avg_delta, "spike_ratio": spike_ratio},
                ))

        # Signal 6: Cross-market correlation (crypto moves → prediction markets)
        if self._crypto_snapshot:
            q_lower = question.lower()
            event_title = event.get("title", "").lower()
            # Combine question + event title for broader matching
            text_to_search = f"{q_lower} {event_title}"
            # Use word boundary matching to avoid false positives (e.g., "sol" in "dissolved")
            q_words = set(text_to_search.split())
            # Strip punctuation from words for cleaner matching
            import re
            q_words = {re.sub(r'[^a-z0-9]', '', w) for w in q_words}
            crypto_keywords = {
                "bitcoin": "BTCUSDT", "btc": "BTCUSDT", "crypto": "BTCUSDT",
                "ethereum": "ETHUSDT", "eth": "ETHUSDT",
                "solana": "SOLUSDT", "sol": "SOLUSDT",
                "xrp": "XRPUSDT", "ripple": "XRPUSDT",
                "binance": "BNBUSDT", "bnb": "BNBUSDT",
                "dogecoin": "DOGEUSDT", "doge": "DOGEUSDT",
                "stablecoin": "BTCUSDT", "usdt": "BTCUSDT", "usdc": "BTCUSDT",
                "defi": "ETHUSDT", "nft": "ETHUSDT",
                # Broader crypto-related terms
                "blockchain": "BTCUSDT", "web3": "ETHUSDT", "token": "BTCUSDT",
                "mining": "BTCUSDT", "halving": "BTCUSDT", "satoshi": "BTCUSDT",
            }
            matched_symbol = None
            for keyword, symbol in crypto_keywords.items():
                if keyword in q_words:  # exact word match only
                    matched_symbol = symbol
                    break
            
            if matched_symbol and self.scan_count < 50:
                logger.info("Cross-market keyword hit: '%s' -> %s, crypto_change=%s, yes=%.3f",
                            matched_symbol, matched_symbol,
                            self._crypto_snapshot.get(matched_symbol, '?'), yes_price)

            if matched_symbol and matched_symbol in self._crypto_snapshot:
                crypto_change = self._crypto_snapshot[matched_symbol]
                if abs(crypto_change) > 0.1:  # >0.1% move in crypto
                    # If crypto pumped, YES for "will BTC hit X?" should be more likely
                    if crypto_change > 0 and yes_price < 0.85:
                        conf = min(abs(crypto_change) * 5.0, 0.75)  # 0.1% = 0.50, 0.15%+ = 0.75 (capped)
                        signals.append(AlphaSignal(
                            signal_type="cross_market",
                            market_id=market_id,
                            question=question,
                            side="YES",
                            confidence=conf,
                            price=yes_price,
                            reason=f"{matched_symbol} up {crypto_change:.1f}% — {question[:40]} more likely YES",
                            metadata={"crypto_symbol": matched_symbol, "crypto_change": crypto_change},
                        ))
                    elif crypto_change < 0 and yes_price > 0.15:
                        conf = min(abs(crypto_change) * 5.0, 0.75)  # 0.1% = 0.50, 0.15%+ = 0.75 (capped)
                        signals.append(AlphaSignal(
                            signal_type="cross_market",
                            market_id=market_id,
                            question=question,
                            side="NO",
                            confidence=conf,
                            price=no_price,
                            reason=f"{matched_symbol} down {abs(crypto_change):.1f}% — {question[:40]} more likely NO",
                            metadata={"crypto_symbol": matched_symbol, "crypto_change": crypto_change},
                        ))
                elif self.scan_count < 50:  # Debug: log near-misses while tuning
                    logger.info("Cross-market near-miss: %s change=%.2f%% (threshold: 0.1%%) for %s",
                                matched_symbol, crypto_change, question[:50])

        # Signal 7: News sentiment (breaking news matching market keywords)
        if self._news_headlines:
            # Lower threshold: 3+ char words for better entity matching (Ukraine, Trump, BTC, etc.)
            q_words = set(w.lower() for w in question.split() if len(w) >= 3)
            # Remove common stop words
            stop_words = {"the", "and", "for", "are", "but", "not", "you", "all", "can", "had", "her", "was", "one", "our", "out", "has", "have", "been", "some", "them", "than", "its", "over", "such", "that", "this", "with", "will", "each", "from", "they", "into", "would", "when", "what", "there", "their", "which", "could", "going", "about", "after", "before", "between", "through", "under", "until", "where", "while", "will", "by", "do", "if", "in", "is", "it", "of", "on", "to", "up", "as", "at", "an", "or"}
            q_words -= stop_words
            if q_words:
                for headline in self._news_headlines:
                    h_lower = headline.lower()
                    # Count matching words (substring match for entities)
                    matches = sum(1 for w in q_words if w in h_lower)
                    if matches >= 1:  # at least 1 meaningful word match
                        # More matches = higher confidence
                        sentiment_boost = min(0.25 + matches * 0.12, 0.65)
                        if yes_price > 0.4:
                            signals.append(AlphaSignal(
                                signal_type="news_sentiment",
                                market_id=market_id,
                                question=question,
                                side="YES",
                                confidence=sentiment_boost,
                                price=yes_price,
                                reason=f"News match ({matches} words): \"{headline[:60]}\" → YES likely",
                                metadata={"matching_words": matches, "headline": headline[:80]},
                            ))
                        elif no_price > 0.4:
                            signals.append(AlphaSignal(
                                signal_type="news_sentiment",
                                market_id=market_id,
                                question=question,
                                side="NO",
                                confidence=sentiment_boost,
                                price=no_price,
                                reason=f"News match ({matches} words): \"{headline[:60]}\" → NO likely",
                                metadata={"matching_words": matches, "headline": headline[:80]},
                            ))
                        break  # only use first matching headline

        # Signal 8: Liquidity alpha (illiquid market + high price = stale odds, edge)
        # If liquidity is low but volume is decent, market may be mispriced
        # FILTER: Skip for low-liquidity markets (unreliable signal)
        if liquidity >= LOW_LIQUIDITY_THRESHOLD and liquidity > 0 and volume > self.min_volume * 3:
            liq_ratio = liquidity / volume
            if liq_ratio < 0.05:  # very low liquidity relative to volume = stale market
                # Price is likely stale — bet toward 0.50 (mean reversion)
                if yes_price > 0.70:
                    side = "NO"
                    entry_price = no_price
                    dist = yes_price - 0.50
                elif 0.05 < yes_price < 0.30:  # min 5c floor — no lottery tickets
                    side = "YES"
                    entry_price = yes_price
                    dist = 0.50 - yes_price
                else:
                    side = None
                    entry_price = 0
                    dist = 0

                if side and dist > 0.05:
                    conf = min(dist * 2 * (1.0 / max(liq_ratio * 10, 0.1)), 0.70)
                    if conf > 0.20:
                        signals.append(AlphaSignal(
                            signal_type="liquidity_alpha",
                            market_id=market_id,
                            question=question,
                            side=side,
                            confidence=conf,
                            price=entry_price,
                            reason=f"Stale market: liq/vol={liq_ratio:.3f}, price={entry_price:.3f}. Mean reversion to 0.50.",
                            metadata={"liq_vol_ratio": liq_ratio, "distance_to_mid": dist},
                        ))

        if self.disabled_signal_types:
            signals = [s for s in signals if s.signal_type not in self.disabled_signal_types]

        return signals

    def _score_opportunities(self, signals: List[AlphaSignal]) -> List[Dict]:
        """Aggregate signals per market and rank by composite confidence."""
        # Group signals by (market_id, side)
        grouped: Dict[Tuple[str, str], List[AlphaSignal]] = {}
        for sig in signals:
            key = (sig.market_id, sig.side)
            if key not in grouped:
                grouped[key] = []
            grouped[key].append(sig)

        scored = []
        for (market_id, side), sigs in grouped.items():
            # Weighted composite confidence
            total_weight = 0
            weighted_conf = 0
            signal_types = []
            best_price = 0

            for sig in sigs:
                weight = SIGNAL_WEIGHTS.get(sig.signal_type, 0.1)
                weighted_conf += sig.confidence * weight
                total_weight += weight
                signal_types.append(sig.signal_type)
                best_price = sig.price

            composite_conf = weighted_conf / total_weight if total_weight > 0 else 0

            # Bonus for multiple signals agreeing
            if len(sigs) >= 3:
                composite_conf = min(composite_conf * 1.3, 1.0)
            elif len(sigs) >= 2:
                composite_conf = min(composite_conf * 1.15, 1.0)

            scored.append({
                "market_id": market_id,
                "side": side,
                "confidence": composite_conf,
                "price": best_price,
                "signals": signal_types,
                "signal_count": len(sigs),
                "question": sigs[0].question,
                "event_title": sigs[0].metadata.get("event_title", ""),
                "reasons": [s.reason for s in sigs],
            })

        # Sort by confidence descending
        scored.sort(key=lambda x: -x["confidence"])
        return scored

    def _kelly_size(self, confidence: float, price: float) -> float:
        """Calculate position size using quarter-Kelly criterion.
        
        Kelly formula: f* = (bp - q) / b
        where b = odds (payout / stake), p = win prob, q = 1 - p
        For prediction markets: b = (1 - price) / price, p = confidence
        """
        if price <= 0 or price >= 1 or confidence <= 0:
            return self.position_size  # fallback to default
        
        b = (1.0 - price) / price  # implied odds
        q = 1.0 - confidence
        kelly_pct = (b * confidence - q) / b
        
        # Quarter-Kelly (conservative) and capped
        kelly_pct = max(0, min(kelly_pct * KELLY_FRACTION, 0.10))  # max 10% of bankroll
        
        # Size based on current bankroll
        size = self.bankroll * kelly_pct
        
        # Floor and cap
        size = max(min(size, self.position_size * 2), 1.0)  # min $1, max 2x default
        size = min(size, self.bankroll * 0.10)  # never more than 10% of bankroll
        
        return round(size, 2)

    async def _maybe_enter(self, opp: Dict, events: List[Dict]) -> bool:
        """Enter a paper position if conditions met."""
        # Check bankroll
        if self.bankroll < MIN_BANKROLL_USDC:
            logger.warning("Bankroll too low ($%.2f < $%.0f), skipping entry", self.bankroll, MIN_BANKROLL_USDC)
            return False

        # Check if we already have a position in this market
        for pos in self.positions.values():
            if pos.market_id == opp["market_id"] and not pos.resolved:
                logger.debug("Already have position in %s, skipping", opp["market_id"][:12])
                return False

        # Check loss cooldown: skip re-entry for 48h after a stop-loss on this market
        loss_ts = self._market_loss_cooldown.get(opp["market_id"])
        if loss_ts and (time.time() - loss_ts) < self._loss_cooldown_seconds:
            hours_left = (self._loss_cooldown_seconds - (time.time() - loss_ts)) / 3600
            logger.debug("Market %s in loss cooldown (%.1fh left), skipping", opp["market_id"][:12], hours_left)
            return False

        # Check max positions
        active_positions = sum(1 for p in self.positions.values() if not p.resolved)
        if active_positions >= self.max_positions:
            logger.info("Max positions reached (%d/%d), skipping entry", active_positions, self.max_positions)
            return False

        # ── Dry-run mode: log but don't execute ──
        if DRY_RUN_MODE:
            logger.info("DRY RUN: would enter %s/%s conf=%.3f price=%.3f", opp["side"], opp["market_id"][:20], opp["confidence"], opp["price"])
            signal = AlphaSignal(
                market_id=opp["market_id"],
                question=opp["question"],
                side=opp["side"],
                price=opp["price"],
                signal_type="+".join(opp["signals"]),
                confidence=opp["confidence"],
                reason="dry_run",
            )
            self._log_dry_run_trade(signal, opp["confidence"])
            return False

        # Check min edge: skip positions with no realistic profit potential
        entry_price = opp["price"]
        if entry_price > 0:
            max_gain_pct = 0.0 if entry_price >= 1.0 else (1.0 - entry_price) / entry_price
            if max_gain_pct < MIN_EDGE_PCT:
                logger.info(
                    "Insufficient edge: %s/%s price=%.4f max_gain=%.2f%% < %.0f%%",
                    opp["side"], opp["market_id"][:20], entry_price,
                    max_gain_pct * 100, MIN_EDGE_PCT * 100,
                )
                return False

        # Create paper position — Kelly criterion sizing
        logger.info(
            "ENTERING: %s/%s conf=%.3f price=%.3f signals=%s bankroll=$%.2f",
            opp["side"], opp["market_id"][:30], opp["confidence"],
            opp["price"], opp["signals"], self.bankroll,
        )
        position_id = f"poly_{uuid.uuid4().hex[:12]}"
        entry_price = opp["price"]
        size = self._kelly_size(opp["confidence"], entry_price)
        shares = size / entry_price if entry_price > 0 else 0

        position = PaperPosition(
            position_id=position_id,
            market_id=opp["market_id"],
            question=opp["question"],
            side=opp["side"],
            entry_price=entry_price,
            current_price=entry_price,
            size_usdc=size,
            shares=shares,
            entry_time=time.time(),
            last_update_time=time.time(),
            event_title=opp.get("event_title", ""),
            end_date=opp.get("end_date"),
            signals=opp["signals"],
            confidence=opp["confidence"],
        )

        self.positions[position_id] = position

        # Record trade
        trade = PaperTrade(
            trade_id=f"pt_{uuid.uuid4().hex[:12]}",
            position_id=position_id,
            market_id=opp["market_id"],
            question=opp["question"],
            side=opp["side"],
            action="OPEN",
            price=entry_price,
            size_usdc=size,
            shares=shares,
            pnl=0.0,
            timestamp=time.time(),
            signals=opp["signals"],
        )
        self.trades.append(trade)
        self.total_trades += 1

        # Deduct from bankroll
        self.bankroll -= size
        self._journal_trade("OPEN", position)

        # Notification
        signal_str = "+".join(opp["signals"][:3])
        self._notify(
            f"ALPHA OPEN {opp['side']} @ {entry_price:.3f} [{signal_str}] conf={opp['confidence']:.0%} | {opp['question'][:50]}",
            level="success",
            metadata={"position_id": position_id, "confidence": opp["confidence"], "signals": opp["signals"]},
        )

        logger.info(
            "Alpha OPEN: %s %s @ %.3f conf=%.0f%% signals=%s | %s",
            opp["side"], opp["market_id"][:12], entry_price,
            opp["confidence"] * 100, "+".join(opp["signals"]),
            opp["question"][:50],
        )
        return True

    async def _update_positions(self, events: List[Dict]):
        """Update current prices and P&L for all open positions.

        Drawdown is evaluated once, after every price in this snapshot is
        applied: a close in the middle of the loop must not mix new and old
        prices of different positions.
        """
        self._defer_drawdown = True
        try:
            await self._update_positions_inner(events)
        finally:
            self._defer_drawdown = False
        if getattr(self, "_unpriced_positions", 0):
            # A peak or drawdown from a partly stale book would be wrong in
            # either direction: wait for a scan that prices every position.
            logger.warning("Drawdown not evaluated: %d held position(s) unpriced", self._unpriced_positions)
        else:
            self._check_drawdown()

    async def _update_positions_inner(self, events: List[Dict]):
        price_map: Dict[str, Dict[str, float]] = {}
        for event in events:
            for market in event.get("markets", []):
                mid = market.get("conditionId", "")
                if not mid:
                    continue

                outcome_prices = market.get("outcomePrices", "[]")
                if isinstance(outcome_prices, str):
                    try:
                        outcome_prices = json.loads(outcome_prices)
                    except Exception:
                        continue

                if len(outcome_prices) >= 2:
                    price_map[mid] = {
                        "yes": float(outcome_prices[0]),
                        "no": float(outcome_prices[1]),
                    }

                # Check if resolved
                if market.get("resolved", False):
                    for pos in self.positions.values():
                        if pos.market_id == mid and not pos.resolved:
                            await self._resolve_position(pos, market)

        # Update prices for open positions. A held market missing from this
        # scan (e.g. closed, filtered out) keeps a stale price: count it so no
        # new position is opened on an equity that is not fully valued.
        self._unpriced_positions = sum(
            1 for pos in self.positions.values() if not pos.resolved and pos.market_id not in price_map
        )
        for pos in self.positions.values():
            if pos.resolved:
                continue

            if pos.market_id in price_map:
                prices = price_map[pos.market_id]
                if pos.side == "YES":
                    pos.current_price = prices.get("yes", pos.current_price)
                else:
                    pos.current_price = prices.get("no", pos.current_price)

                pos.last_update_time = time.time()

                # Calculate P&L
                if pos.entry_price > 0:
                    pos.pnl = (pos.current_price - pos.entry_price) * pos.shares
                    pos.pnl_pct = ((pos.current_price - pos.entry_price) / pos.entry_price) * 100

                # Check exit conditions
                await self._check_exit(pos)

        # Update total P&L
        self.total_pnl = sum(p.pnl for p in self.positions.values())

    async def _check_exit(self, position: PaperPosition):
        """Check if position should be closed (take profit / stop loss / time)."""
        if position.resolved:
            return

        reason = None

        # Take profit
        if position.pnl_pct >= TAKE_PROFIT_PCT * 100:
            reason = f"TAKE PROFIT: +{position.pnl_pct:.1f}% (target: {TAKE_PROFIT_PCT*100:.0f}%)"

        # Stop loss
        elif position.pnl_pct <= STOP_LOSS_PCT * 100:
            reason = f"STOP LOSS: {position.pnl_pct:.1f}% (limit: {STOP_LOSS_PCT*100:.0f}%)"

        # Max hold time exceeded
        elif (time.time() - position.entry_time) > MAX_HOLD_DAYS * 86400:
            reason = f"MAX HOLD: {MAX_HOLD_DAYS}d exceeded, closing stale position"

        # No edge: position can never reach take-profit threshold
        elif position.entry_price > 0:
            max_gain_pct = 0.0 if position.entry_price >= 1.0 else (1.0 - position.entry_price) / position.entry_price
            if max_gain_pct < MIN_EDGE_PCT:
                reason = f"NO EDGE: max possible gain {max_gain_pct*100:.1f}% < {MIN_EDGE_PCT*100:.0f}% threshold"

        if reason:
            await self._close_position(position, reason)

    async def _close_position(self, position: PaperPosition, reason: str):
        """Close a paper position."""
        position.resolved = True

        if position.pnl > 0:
            self.winning_trades += 1

        # Per-signal PnL tracking
        for sig in position.signals:
            self.signal_pnl[sig] = self.signal_pnl.get(sig, 0.0) + position.pnl
            self.signal_trade_count[sig] = self.signal_trade_count.get(sig, 0) + 1
            if position.pnl > 0:
                self.signal_win_count[sig] = self.signal_win_count.get(sig, 0) + 1

        # Return capital + P&L to bankroll
        self.bankroll += position.size_usdc + position.pnl
        self.peak_bankroll = max(self.peak_bankroll, self.bankroll)

        trade = PaperTrade(
            trade_id=f"pt_{uuid.uuid4().hex[:12]}",
            position_id=position.position_id,
            market_id=position.market_id,
            question=position.question,
            side=position.side,
            action="CLOSE",
            price=position.current_price,
            size_usdc=position.size_usdc,
            shares=position.shares,
            pnl=position.pnl,
            timestamp=time.time(),
            signals=position.signals,
        )
        self.trades.append(trade)
        self._journal_trade("CLOSE", position, reason=reason)

        result = "WIN" if position.pnl > 0 else "LOSS"
        self._notify(
            f"{result} ({reason}): {position.side} PnL=${position.pnl:.4f} ({position.pnl_pct:.1f}%) | {position.question[:50]}",
            level="success" if position.pnl > 0 else "warning",
            metadata={"position_id": position.position_id, "pnl": position.pnl, "reason": reason},
        )

        logger.info(
            "Alpha %s (%s): %s PnL=$%.4f (%.1f%%) signals=%s | %s",
            result, reason[:20], position.side, position.pnl, position.pnl_pct,
            "+".join(position.signals), position.question[:50],
        )
        # Log per-signal PnL summary every 10 closes
        total_resolved = sum(self.signal_trade_count.values())
        if total_resolved % 10 == 0:
            self._log_signal_pnl_summary()

        # Record loss cooldown so we don't re-enter this market for 48h
        if position.pnl < 0:
            self._market_loss_cooldown[position.market_id] = time.time()

        # Kill switch tracking
        self._on_position_closed(position)

    async def _resolve_position(self, position: PaperPosition, market: Dict):
        """Resolve a position when market ends."""
        outcome_prices = market.get("outcomePrices", "[]")
        if isinstance(outcome_prices, str):
            try:
                outcome_prices = json.loads(outcome_prices)
            except Exception:
                return

        if len(outcome_prices) < 2:
            return

        yes_price = float(outcome_prices[0])
        no_price = float(outcome_prices[1])

        if position.side == "YES":
            final_price = yes_price
        else:
            final_price = no_price

        position.current_price = final_price
        position.resolved = True
        position.pnl = (final_price - position.entry_price) * position.shares
        position.pnl_pct = ((final_price - position.entry_price) / position.entry_price) * 100

        if position.pnl > 0:
            self.winning_trades += 1

        # Per-signal PnL tracking
        for sig in position.signals:
            self.signal_pnl[sig] = self.signal_pnl.get(sig, 0.0) + position.pnl
            self.signal_trade_count[sig] = self.signal_trade_count.get(sig, 0) + 1
            if position.pnl > 0:
                self.signal_win_count[sig] = self.signal_win_count.get(sig, 0) + 1

        # Return capital + P&L to bankroll
        self.bankroll += position.size_usdc + position.pnl
        self.peak_bankroll = max(self.peak_bankroll, self.bankroll)

        trade = PaperTrade(
            trade_id=f"pt_{uuid.uuid4().hex[:12]}",
            position_id=position.position_id,
            market_id=position.market_id,
            question=position.question,
            side=position.side,
            action="CLOSE",
            price=final_price,
            size_usdc=position.size_usdc,
            shares=position.shares,
            pnl=position.pnl,
            timestamp=time.time(),
            signals=position.signals,
        )
        self.trades.append(trade)
        self._journal_trade("RESOLVE", position, reason="resolved")

        result = "WIN" if position.pnl > 0 else "LOSS"
        self._notify(
            f"{result}: {position.side} @ {position.entry_price:.3f} -> {final_price:.3f} | PnL: ${position.pnl:.4f} | {position.question[:50]}",
            level="success" if position.pnl > 0 else "warning",
            metadata={"position_id": position.position_id, "pnl": position.pnl},
        )

        logger.info(
            "Alpha %s: %s PnL=$%.4f (%.1f%%) signals=%s | %s",
            result, position.side, position.pnl, position.pnl_pct,
            "+".join(position.signals), position.question[:50],
        )
        # Log per-signal PnL summary every 10 closes
        total_resolved = sum(self.signal_trade_count.values())
        if total_resolved % 10 == 0:
            self._log_signal_pnl_summary()

        # Kill switch tracking
        self._on_position_closed(position)

    def _log_signal_pnl_summary(self):
        """Log per-signal-type PnL breakdown for tuning analysis."""
        logger.info("=== Per-Signal PnL Summary ===")
        for sig_type in SIGNAL_WEIGHTS:
            pnl = self.signal_pnl.get(sig_type, 0.0)
            trades = self.signal_trade_count.get(sig_type, 0)
            wins = self.signal_win_count.get(sig_type, 0)
            win_rate = (wins / trades * 100) if trades > 0 else 0
            logger.info(
                "  %-18s: PnL=$%+8.4f  trades=%3d  win_rate=%5.1f%%",
                sig_type, pnl, trades, win_rate,
            )
        logger.info("==============================")

    # ── Kill Switch Methods ────────────────────────────────────────────────────

    def _on_position_closed(self, position: PaperPosition):
        """Track kill switch metrics after every position close/resolve."""
        # Daily PnL tracking
        self._daily_pnl += position.pnl

        # Consecutive loss tracking
        if position.pnl < 0:
            self._consecutive_losses += 1
        else:
            self._consecutive_losses = 0

        # Check kill switch conditions
        if self._daily_pnl <= -DAILY_LOSS_LIMIT_USDC:
            self._trigger_kill_switch(
                f"Daily loss limit hit: ${self._daily_pnl:.2f} (limit: -${DAILY_LOSS_LIMIT_USDC:.2f})",
                rule="daily_loss",
            )
        elif self._consecutive_losses >= MAX_CONSECUTIVE_LOSSES:
            self._trigger_kill_switch(
                f"Consecutive losses: {self._consecutive_losses} (max: {MAX_CONSECUTIVE_LOSSES})",
                rule="consecutive_losses",
            )
        elif not getattr(self, "_defer_drawdown", False):
            # Inside a price update the check runs once at its end.
            self._check_drawdown()

    # ── Mark-to-market equity (post-mortem 2026-11-29, CR-25-10) ──────────

    def _open_positions(self):
        return [p for p in self.positions.values() if not p.resolved]

    def equity(self) -> float:
        """Cash plus open positions at their current market price."""
        return self.bankroll + sum(p.shares * p.current_price for p in self._open_positions())

    def deployed_usdc(self) -> float:
        """Stakes currently in open positions (capital at work, not a loss)."""
        return sum(p.size_usdc for p in self._open_positions())

    def _update_peak_equity(self) -> float:
        eq = self.equity()
        self.peak_equity = max(self.peak_equity, eq)
        return eq

    def drawdown(self) -> float:
        """Fractional drawdown of mark-to-market equity from its peak.

        Read-only: status and performance reads must not move the peak (a
        half-priced book could set a false one). _check_drawdown updates it.
        """
        eq = self.equity()
        peak = max(self.peak_equity, eq)
        return max(0.0, (peak - eq) / peak) if peak > 0 else 0.0

    def _check_drawdown(self):
        """Trip the kill switch when equity is MAX_DRAWDOWN_PCT below its peak.

        Before 2026-11-29 this used cash after stakes, so deployed capital
        counted as loss and the switch could fire with no loss at all.
        """
        self._update_peak_equity()
        dd = self.drawdown()
        if dd >= MAX_DRAWDOWN_PCT:
            self._trigger_kill_switch(
                f"Max drawdown hit: {dd*100:.1f}% of mark-to-market equity "
                f"(equity ${self.equity():.2f}, peak ${self.peak_equity:.2f}, "
                f"deployed ${self.deployed_usdc():.2f}; limit {MAX_DRAWDOWN_PCT*100:.0f}%)",
                rule="max_drawdown",
            )

    def _trigger_kill_switch(self, reason: str, rule: str = "unknown"):
        """Activate kill switch — stop all trading — and record why.

        The event keeps the rule that fired and the book at that moment, in
        memory, in the Redis state and in the journal: the 2026-06 halt could
        not be explained because none of this was kept.
        """
        if not self._kill_switch_active:
            self._kill_switch_active = True
            self._kill_reason = reason
            event = self._kill_event_snapshot(reason, rule)
            self.kill_events.append(event)
            self.kill_events = self.kill_events[-MAX_KILL_EVENTS:]
            self._journal({"event": "kill_switch", **event})
            logger.error("KILL SWITCH ACTIVATED [%s]: %s", rule, reason)
            self._notify(f"KILL SWITCH: {reason}", level="critical", metadata={"rule": rule})

    def _kill_event_snapshot(self, reason: str, rule: str) -> Dict:
        open_positions = [
            {
                "position_id": p.position_id,
                "market_id": p.market_id,
                "side": p.side,
                "stake_usdc": round(p.size_usdc, 4),
                "entry_price": p.entry_price,
                "current_price": p.current_price,
                "pnl": round(p.pnl, 4),
                "signals": list(p.signals),
            }
            for p in self._open_positions()
        ]
        return {
            "at": time.time(),
            "rule": rule,
            "reason": reason,
            "cash": round(self.bankroll, 4),
            "equity": round(self.equity(), 4),
            "peak_equity": round(self.peak_equity, 4),
            "deployed_usdc": round(self.deployed_usdc(), 4),
            "drawdown_pct": round(self.drawdown() * 100, 2),
            "daily_pnl": round(self._daily_pnl, 4),
            "consecutive_losses": self._consecutive_losses,
            "api_failures": self._api_failure_count,
            "open_positions": open_positions,
            "recent_trades": [t.to_dict() for t in self.trades[-20:]],
        }

    def _journal(self, record: Dict):
        """Append one JSON line to the journal; never raises."""
        try:
            path = self.journal_path
            parent = os.path.dirname(path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps({"ts": time.time(), **record}, default=str) + "\n")
        except Exception as e:
            logger.warning("Paper journal write failed (%s): %s", self.journal_path, e)

    def _journal_trade(self, action: str, position: "PaperPosition", reason: str = ""):
        self._journal(
            {
                "event": "trade",
                "action": action,
                "reason": reason,
                "position_id": position.position_id,
                "market_id": position.market_id,
                "side": position.side,
                "entry_price": position.entry_price,
                "price": position.current_price,
                "stake_usdc": position.size_usdc,
                "shares": position.shares,
                "pnl": position.pnl,
                "signals": list(position.signals),
                "cash_after": self.bankroll,
            }
        )

    def reset_kill_switch(self):
        """Manual reset of kill switch (via API). Also resets peak bankroll to current to clear drawdown."""
        self._journal(
            {
                "event": "kill_reset",
                "previous_reason": self._kill_reason,
                "cash": self.bankroll,
                "equity": self.equity(),
                "peak_equity": self.peak_equity,
            }
        )
        self._kill_switch_active = False
        self._kill_reason = ""
        self._consecutive_losses = 0
        self._daily_pnl = 0.0
        self._api_failure_count = 0  # Reset API failure counter
        # Reset peaks to current so drawdown is 0% — prevents immediate re-trigger
        self.peak_bankroll = self.bankroll
        self.peak_equity = self.equity()
        logger.info("Kill switch manually reset (peak_bankroll=%.2f, current=%.2f)", self.peak_bankroll, self.bankroll)
        # Persist the reset state when called from an async API context. The
        # monitor/tests may call this synchronously, where create_task() would
        # raise and leave an unawaited coroutine behind.
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        loop.create_task(self._save_state())

    # ── Market Filtering ───────────────────────────────────────────────────────

    def _filter_events(self, events: List[Dict]) -> List[Dict]:
        """Filter events by allowlist/blocklist."""
        if not self._market_allowlist and not self._market_blocklist:
            return events

        filtered = []
        for event in events:
            title = event.get("title", "").lower()
            slug = event.get("slug", "").lower()
            text = f"{title} {slug}"

            # Blocklist check: skip if any blocked keyword matches
            if self._market_blocklist:
                if any(kw in text for kw in self._market_blocklist):
                    continue

            # Allowlist check: skip if allowlist is set and no keyword matches
            if self._market_allowlist:
                if not any(kw in text for kw in self._market_allowlist):
                    continue

            filtered.append(event)

        if len(filtered) < len(events):
            logger.info("Market filter: %d -> %d events (blocklist+allowlist)", len(events), len(filtered))
        return filtered

    # ── Dry-Run Mode ───────────────────────────────────────────────────────────

    def _log_dry_run_trade(self, signal: AlphaSignal, confidence: float):
        """Log a 'would-trade' entry in dry-run mode without executing."""
        entry = {
            "timestamp": time.time(),
            "market_id": signal.market_id,
            "question": signal.question[:80],
            "side": signal.side,
            "price": signal.price,
            "confidence": round(confidence, 3),
            "signals": signal.signal_type,
            "size": self.position_size,
            "expected_max_loss": round(self.position_size * abs(STOP_LOSS_PCT), 2),
        }
        self.dry_run_trades.append(entry)
        # Keep only last 200
        if len(self.dry_run_trades) > 200:
            self.dry_run_trades = self.dry_run_trades[-200:]
        logger.info(
            "DRY-RUN WOULD-TRADE: %s %s @ $%.4f conf=%.3f signals=%s | %s",
            signal.side, signal.market_id[:12], signal.price, confidence,
            signal.signal_type, signal.question[:50],
        )

    def _update_history(self, events: List[Dict]):
        """Update price and volume history for momentum/volume detection."""
        for event in events:
            for market in event.get("markets", []):
                mid = market.get("conditionId", "")
                if not mid:
                    continue

                outcome_prices = market.get("outcomePrices", "[]")
                if isinstance(outcome_prices, str):
                    try:
                        outcome_prices = json.loads(outcome_prices)
                    except Exception:
                        continue

                if len(outcome_prices) >= 2:
                    yes_price = float(outcome_prices[0])
                    if mid not in self.price_history:
                        self.price_history[mid] = []
                    self.price_history[mid].append((time.time(), yes_price))
                    # Trim history
                    if len(self.price_history[mid]) > self.max_history:
                        self.price_history[mid] = self.price_history[mid][-self.max_history:]

                volume = float(market.get("volume", 0) or 0)
                if mid not in self.volume_history:
                    self.volume_history[mid] = []
                    # Seed baseline on first encounter so volume_spike can fire next scan
                    if volume > 0:
                        self.volume_history[mid].append(volume)
                self.volume_history[mid].append(volume)
                if len(self.volume_history[mid]) > self.max_history:
                    self.volume_history[mid] = self.volume_history[mid][-self.max_history:]
                
                # Compute volume delta (rate of change) for spike detection
                if mid not in self.volume_delta_history:
                    self.volume_delta_history[mid] = []
                if len(self.volume_history[mid]) >= 2:
                    delta = self.volume_history[mid][-1] - self.volume_history[mid][-2]
                    if delta > 0:
                        self.volume_delta_history[mid].append(delta)
                        if len(self.volume_delta_history[mid]) > self.max_history:
                            self.volume_delta_history[mid] = self.volume_delta_history[mid][-self.max_history:]

    async def _fetch_events(self) -> List[Dict]:
        """Fetch active events from Polymarket Gamma API (paginated, up to 150)."""
        all_events = []
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                for offset in range(0, 150, 50):  # 3 pages x 50 = 150 events
                    resp = await client.get(
                        f"{GAMMA_API}/events",
                        params={"limit": 50, "offset": offset, "active": "true", "closed": "false"},
                    )
                    resp.raise_for_status()
                    page = resp.json()
                    if not page:
                        break  # no more pages
                    all_events.extend(page)
        except Exception as e:
            logger.error("Failed to fetch Polymarket events: %s", e)
        return all_events

    async def _fetch_held_markets(self, events: List[Dict]) -> List[Dict]:
        """Held markets missing from ``events``, fetched by conditionId and
        wrapped as one pseudo-event (closed markets included). Empty on any
        failure: those positions then stay unpriced and block new entries."""
        listed = {m.get("conditionId") for e in events for m in e.get("markets", [])}
        missing = sorted(
            {p.market_id for p in self.positions.values() if not p.resolved and p.market_id not in listed}
        )
        if not missing:
            return []
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    f"{GAMMA_API}/markets", params=[("condition_ids", cid) for cid in missing]
                )
                resp.raise_for_status()
                markets = [m for m in resp.json() or [] if isinstance(m, dict) and m.get("conditionId") in missing]
        except Exception as e:
            logger.warning("Failed to fetch %d held market(s) by conditionId: %s", len(missing), e)
            return []
        return [{"markets": markets}] if markets else []

    async def _fetch_crypto_snapshot(self):
        """Fetch current crypto price changes for cross-market signals."""
        # Try multiple Binance endpoints
        endpoints = [
            "https://api.binance.com/api/v3/ticker/24hr",
            "https://api1.binance.com/api/v3/ticker/24hr",
            "https://api2.binance.com/api/v3/ticker/24hr",
        ]
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                for endpoint in endpoints:
                    try:
                        resp = await client.get(endpoint)
                        if resp.status_code != 200:
                            continue
                        data = resp.json()
                        target_symbols = {"BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "BNBUSDT", "DOGEUSDT"}
                        for item in data:
                            symbol = item.get("symbol", "")
                            if symbol in target_symbols:
                                change_pct = float(item.get("priceChangePercent", 0))
                                self._crypto_snapshot[symbol] = change_pct
                        if self._crypto_snapshot:
                            break  # got data, stop trying endpoints
                    except Exception:
                        continue
        except Exception as e:
            logger.debug("Crypto snapshot failed: %s", e)

    async def _fetch_news_headlines(self):
        """Fetch latest news headlines for sentiment signal."""
        now = time.time()
        if now - self._news_last_fetch < self._news_fetch_interval:
            return  # use cached headlines

        headlines = []
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                for feed_url in NEWS_FEEDS:
                    try:
                        resp = await client.get(feed_url)
                        if resp.status_code != 200:
                            continue
                        # Simple XML parsing without lxml dependency
                        import re
                        titles = re.findall(r'<title><!\[CDATA\[(.*?)\]\]></title>', resp.text)
                        if not titles:
                            titles = re.findall(r'<title>(.*?)</title>', resp.text)
                        headlines.extend(titles[:15])  # top 15 per feed
                    except Exception:
                        continue
        except Exception as e:
            logger.debug("News fetch failed: %s", e)

        if headlines:
            self._news_headlines = headlines[:50]  # keep top 50
            self._news_last_fetch = now
            logger.debug("Fetched %d news headlines", len(headlines))

    def _notify(self, message: str, level: str = "info", metadata: Optional[Dict] = None):
        """Add notification to recent list."""
        self.notifications.append({
            "timestamp": time.time(),
            "level": level,
            "message": message,
            "metadata": metadata or {},
        })
        if len(self.notifications) > self.max_notifications:
            self.notifications = self.notifications[-self.max_notifications:]

    # ── State Persistence ──────────────────────────────────────────────────────

    async def _save_state(self):
        """Persist state to Redis."""
        if not self._redis:
            return
        try:
            data = {
                "positions": {k: v.to_dict() for k, v in self.positions.items()},
                "trades": [t.to_dict() for t in self.trades[-200:]],
                "total_pnl": self.total_pnl,
                "total_trades": self.total_trades,
                "winning_trades": self.winning_trades,
                "scan_count": self.scan_count,
                "last_scan_time": self.last_scan_time,
                "start_time": self.start_time,
                "opportunities_found": self.opportunities_found,
                "bankroll": self.bankroll,
                "peak_bankroll": self.peak_bankroll,
                "equity": self.equity(),
                "peak_equity": self.peak_equity,
                "deployed_usdc": self.deployed_usdc(),
                "signal_pnl": self.signal_pnl,
                "signal_trade_count": self.signal_trade_count,
                "signal_win_count": self.signal_win_count,
                "disabled_signal_types": sorted(self.disabled_signal_types),
                # Kill switch state
                "kill_switch_active": self._kill_switch_active,
                "kill_reason": self._kill_reason,
                "daily_pnl": self._daily_pnl,
                "daily_pnl_date": self._daily_pnl_date,
                "consecutive_losses": self._consecutive_losses,
                "api_failure_count": self._api_failure_count,
                "kill_events": self.kill_events[-MAX_KILL_EVENTS:],
            }
            await self._redis.set("poly_paper:state", json.dumps(data))
        except Exception as e:
            logger.debug("Failed to save poly paper state: %s", e)

    async def _restore_state(self) -> bool:
        """Restore state from Redis."""
        if not self._redis:
            return False
        try:
            raw = await self._redis.get("poly_paper:state")
            if not raw:
                return False
            data = json.loads(raw)

            for pid, pdata in data.get("positions", {}).items():
                self.positions[pid] = PaperPosition.from_dict(pdata)

            for tdata in data.get("trades", []):
                self.trades.append(PaperTrade(**{
                    k: v for k, v in tdata.items() if k in PaperTrade.__dataclass_fields__
                }))

            self.total_pnl = data.get("total_pnl", 0.0)
            self.total_trades = data.get("total_trades", 0)
            self.winning_trades = data.get("winning_trades", 0)
            self.scan_count = data.get("scan_count", 0)
            self.last_scan_time = data.get("last_scan_time", 0.0)
            self.start_time = data.get("start_time", 0.0)
            self.opportunities_found = data.get("opportunities_found", 0)
            self.bankroll = data.get("bankroll", self.bankroll)
            self.peak_bankroll = data.get("peak_bankroll", self.bankroll)
            # Older state has no equity peak: start from the larger of the
            # cash peak and the restored positions' equity (see below).
            self.peak_equity = data.get("peak_equity", self.peak_bankroll)
            # Positions and cash are restored above: the peak is never below
            # the equity they are worth now.
            self.peak_equity = max(self.peak_equity, self.equity())
            # Restore signal PnL tracking (backward compatible)
            self.signal_pnl = data.get("signal_pnl", {sig: 0.0 for sig in SIGNAL_WEIGHTS})
            self.signal_trade_count = data.get("signal_trade_count", {sig: 0 for sig in SIGNAL_WEIGHTS})
            self.signal_win_count = data.get("signal_win_count", {sig: 0 for sig in SIGNAL_WEIGHTS})

            # Restore kill switch state (backward compatible)
            self._kill_switch_active = data.get("kill_switch_active", False)
            self._kill_reason = data.get("kill_reason", "")
            self._daily_pnl = data.get("daily_pnl", 0.0)
            self._daily_pnl_date = data.get("daily_pnl_date", "")
            self._consecutive_losses = data.get("consecutive_losses", 0)
            self._api_failure_count = data.get("api_failure_count", 0)
            self.kill_events = list(data.get("kill_events", []))[-MAX_KILL_EVENTS:]
            if self._kill_switch_active:
                logger.warning("Restored with KILL SWITCH ACTIVE: %s", self._kill_reason)

            logger.info(
                "Restored alpha state: positions=%d trades=%d pnl=$%.4f",
                len(self.positions), len(self.trades), self.total_pnl,
            )
            return True
        except Exception as e:
            logger.warning("Failed to restore alpha state: %s", e)
            return False

    # ── Public API ─────────────────────────────────────────────────────────────

    def get_status(self) -> Dict:
        """Get bot status summary."""
        active = sum(1 for p in self.positions.values() if not p.resolved)
        resolved = sum(1 for p in self.positions.values() if p.resolved)
        win_rate = (self.winning_trades / resolved * 100) if resolved > 0 else 0
        uptime = time.time() - self.start_time if self.start_time > 0 else 0

        return {
            "running": self._running,
            "uptime_seconds": round(uptime),
            "scan_count": self.scan_count,
            "scan_interval": self.scan_interval,
            "last_scan_time": self.last_scan_time,
            "config": {
                "max_positions": self.max_positions,
                "position_size_usdc": self.position_size,
                "min_deviation": self.min_deviation,
                "min_liquidity": self.min_liquidity,
                "min_volume": self.min_volume,
                "scan_interval": self.scan_interval,
                "disabled_signals": sorted(self.disabled_signal_types),
            },
            "positions": {
                "active": active,
                "resolved": resolved,
                "total": len(self.positions),
            },
            "performance": {
                "total_pnl": round(self.total_pnl, 4),
                "total_trades": self.total_trades,
                "winning_trades": self.winning_trades,
                "win_rate_pct": round(win_rate, 1),
                "opportunities_found": self.opportunities_found,
            },
            "alpha": {
                "signals_detected": len(self.recent_signals),
                "signal_types": list(SIGNAL_WEIGHTS.keys()),
                "active_signal_types": [
                    sig for sig in SIGNAL_WEIGHTS.keys()
                    if sig not in self.disabled_signal_types
                ],
                "disabled_signal_types": sorted(self.disabled_signal_types),
                "crypto_tracking": {k: round(v, 2) for k, v in self._crypto_snapshot.items()},
                "price_history_markets": len(self.price_history),
                "news_headlines": len(self._news_headlines),
                "diversity_cap": MAX_POSITIONS_PER_SIGNAL,
                "exit_rules": {
                    "take_profit_pct": TAKE_PROFIT_PCT * 100,
                    "stop_loss_pct": abs(STOP_LOSS_PCT) * 100,
                    "max_hold_days": MAX_HOLD_DAYS,
                },
                "bankroll": {
                    "current": round(self.bankroll, 2),
                    "peak": round(self.peak_bankroll, 2),
                    "equity": round(self.equity(), 2),
                    "peak_equity": round(self.peak_equity, 2),
                    "deployed_usdc": round(self.deployed_usdc(), 2),
                    "drawdown_pct": round(self.drawdown() * 100, 2),
                    "kelly_fraction": KELLY_FRACTION,
                },
            },
        }

    def get_positions(self, active_only: bool = False) -> List[Dict]:
        """Get all positions."""
        positions = self.positions.values()
        if active_only:
            positions = [p for p in positions if not p.resolved]
        else:
            positions = list(positions)

        positions.sort(key=lambda p: p.entry_time, reverse=True)
        return [p.to_dict() for p in positions]

    def get_trades(self, limit: int = 50) -> List[Dict]:
        """Get recent trades."""
        return [t.to_dict() for t in reversed(self.trades[-limit:])]

    def get_notifications(self, limit: int = 20) -> List[Dict]:
        """Get recent notifications."""
        return self.notifications[-limit:]

    def get_performance(self) -> Dict:
        """Get detailed performance metrics."""
        active = [p for p in self.positions.values() if not p.resolved]
        resolved = [p for p in self.positions.values() if p.resolved]

        realized_pnl = sum(p.pnl for p in resolved)
        unrealized_pnl = sum(p.pnl for p in active)

        yes_positions = [p for p in active if p.side == "YES"]
        no_positions = [p for p in active if p.side == "NO"]

        if resolved:
            avg_hold = sum(
                (p.last_update_time - p.entry_time) for p in resolved
            ) / len(resolved) / 3600
        else:
            avg_hold = 0

        # Signal performance breakdown
        signal_wins = {}
        signal_losses = {}
        for p in resolved:
            for sig in p.signals:
                if p.pnl > 0:
                    signal_wins[sig] = signal_wins.get(sig, 0) + 1
                else:
                    signal_losses[sig] = signal_losses.get(sig, 0) + 1

        return {
            "total_pnl": round(self.total_pnl, 4),
            "realized_pnl": round(realized_pnl, 4),
            "unrealized_pnl": round(unrealized_pnl, 4),
            "total_trades": self.total_trades,
            "winning_trades": self.winning_trades,
            "losing_trades": len(resolved) - self.winning_trades,
            "win_rate_pct": round(
                (self.winning_trades / len(resolved) * 100) if resolved else 0, 1
            ),
            "active_positions": len(active),
            "yes_positions": len(yes_positions),
            "no_positions": len(no_positions),
            "avg_hold_hours": round(avg_hold, 1),
            "opportunities_found": self.opportunities_found,
            "scan_count": self.scan_count,
            "bankroll": {
                "current": round(self.bankroll, 2),
                "peak": round(self.peak_bankroll, 2),
                "equity": round(self.equity(), 2),
                "peak_equity": round(self.peak_equity, 2),
                "deployed_usdc": round(self.deployed_usdc(), 2),
                "drawdown_pct": round(self.drawdown() * 100, 1),
                "drawdown_basis": "mark_to_market_equity",
            },
            "signal_performance": {
                sig: {
                    "wins": signal_wins.get(sig, 0),
                    "losses": signal_losses.get(sig, 0),
                    "total": signal_wins.get(sig, 0) + signal_losses.get(sig, 0),
                }
                for sig in SIGNAL_WEIGHTS.keys()
            },
            "signal_pnl": {
                sig: {
                    "pnl": round(self.signal_pnl.get(sig, 0.0), 4),
                    "trades": self.signal_trade_count.get(sig, 0),
                    "wins": self.signal_win_count.get(sig, 0),
                }
                for sig in SIGNAL_WEIGHTS.keys()
            },
            # ── Readiness layer metrics ──
            "kill_switch": {
                "active": self._kill_switch_active,
                "reason": self._kill_reason,
                "daily_pnl": round(self._daily_pnl, 4),
                "consecutive_losses": self._consecutive_losses,
                "api_failures": self._api_failure_count,
                "last_event": self.kill_events[-1] if self.kill_events else None,
            },
            "dry_run_mode": DRY_RUN_MODE,
            "dry_run_trades_count": len(self.dry_run_trades),
            "market_allowlist": self._market_allowlist,
            "market_blocklist": self._market_blocklist,
        }

    def get_signals(self, limit: int = 30) -> List[Dict]:
        """Get recent alpha signals."""
        return [s.to_dict() for s in self.recent_signals[:limit]]


# ── Singleton ──────────────────────────────────────────────────────────────────

_poly_paper_bot: Optional[PolymarketPaperBot] = None


def get_poly_paper_bot() -> PolymarketPaperBot:
    global _poly_paper_bot
    if _poly_paper_bot is None:
        _poly_paper_bot = PolymarketPaperBot()
    return _poly_paper_bot
