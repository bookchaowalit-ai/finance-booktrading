#!/usr/bin/env python3
"""Trade expectancy and P&L attribution (read-only research).

Spec (factor registry CR-15-06, CR-15-10):

* CR-15-06 Expectancy per closed trade, net of every cost:
  ``E = WR * avgWin - (1 - WR) * avgLoss`` (equal to the mean net trade).
  In R: the research strategy has no stop-loss, so there is no initial
  risk per trade; 1R is defined as the average net loss of the losing
  trades (the usual R-multiple convention without stops), and
  ``E_R = E / 1R``. No losing trade means no R.
* CR-15-10 Attribution of the same trades:
  - by cost: gross (before slippage, fees and funding, and before the
    liquidation cap), slippage, fees, funding, liquidation_cap, net.
    Slippage is recovered from the fill prices and the configured bps;
    liquidation_cap is the loss the margin cap took off a liquidated
    trade (>= 0), so ``net = gross - slippage - fees - funding +
    liquidation_cap`` holds exactly for every trade;
  - by signal: long vs short, and by exit reason (signal_flip,
    signal_exit, liquidated, end_of_data);
  - by strategy: one attribution per walk-forward variant; in select mode
    also net P&L by the variant each window chose (walk_forward.py).

Amounts are in the quote currency of the backtest. Python standard library
only. Places no orders, uses no credentials, gives no investment advice.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

COMPONENTS = ("gross", "slippage", "fees", "funding", "liquidation_cap", "net")


def trade_costs(t, slippage_bps: float) -> dict:
    """Cost components of one closed trade (see module docstring)."""
    slip = slippage_bps / 1e4
    if t.side == "long":
        entry_raw = t.entry_price / (1.0 + slip)
        exit_raw = t.exit_price / (1.0 - slip) if slip < 1.0 else t.exit_price
    else:
        entry_raw = t.entry_price / (1.0 - slip) if slip < 1.0 else t.entry_price
        exit_raw = t.exit_price / (1.0 + slip)
    # Signed: a cost with positive bps, a gain with negative bps.
    if t.side == "long":
        slippage = t.qty * ((t.entry_price - entry_raw) + (exit_raw - t.exit_price))
    else:
        slippage = t.qty * ((entry_raw - t.entry_price) + (t.exit_price - exit_raw))
    # P&L at the fill prices before the engine's liquidation cap.
    uncapped = t.qty * ((t.exit_price - t.entry_price) if t.side == "long" else (t.entry_price - t.exit_price))
    cap = max(0.0, t.pnl - uncapped)  # loss the margin cap removed
    net = t.pnl - t.fees - t.funding_paid
    return {
        "gross": uncapped + slippage,
        "slippage": slippage,
        "fees": t.fees,
        "funding": t.funding_paid,
        "liquidation_cap": cap,
        "net": net,
    }


def expectancy(net_pnls: Sequence[float]) -> dict:
    """Expectancy of net trade results, in currency and in R."""
    n = len(net_pnls)
    if n == 0:
        return {
            "trades": 0,
            "win_rate": None,
            "avg_win": None,
            "avg_loss": None,
            "expectancy": None,
            "r_unit": None,
            "expectancy_r": None,
        }
    wins = [p for p in net_pnls if p > 0]
    losses = [-p for p in net_pnls if p < 0]
    wr = len(wins) / n
    avg_win = sum(wins) / len(wins) if wins else 0.0
    avg_loss = sum(losses) / len(losses) if losses else 0.0
    exp = wr * avg_win - (len(losses) / n) * avg_loss
    return {
        "trades": n,
        "win_rate": wr,
        "avg_win": avg_win,
        "avg_loss": avg_loss,
        "expectancy": exp,
        "r_unit": avg_loss if losses else None,
        "expectancy_r": exp / avg_loss if losses else None,
    }


def _sum(rows: Iterable[dict]) -> dict:
    out: dict[str, float] = dict.fromkeys(COMPONENTS, 0.0)
    out["trades"] = 0
    for r in rows:
        for k in COMPONENTS:
            out[k] += r[k]
        out["trades"] += 1
    return out


def attribute(trades: Sequence, slippage_bps, initial_equity: float) -> dict:
    """Totals, expectancy and per-side / per-exit-reason attribution.

    ``slippage_bps`` is one value for every trade, or one value per trade
    (select mode mixes variants), so every group is costed the same way.
    """
    slips = list(slippage_bps) if isinstance(slippage_bps, list | tuple) else [slippage_bps] * len(trades)
    if len(slips) != len(trades):
        raise ValueError("one slippage value per trade is required")
    costed = [(t, trade_costs(t, sb)) for t, sb in zip(trades, slips, strict=True)]
    totals = _sum(c for _, c in costed)
    totals["net_pct_of_equity"] = totals["net"] / initial_equity * 100.0 if initial_equity else 0.0
    by_side: dict[str, list[dict]] = {}
    by_exit: dict[str, list[dict]] = {}
    for t, c in costed:
        by_side.setdefault(t.side, []).append(c)
        by_exit.setdefault(t.reason, []).append(c)
    return {
        "totals": totals,
        "expectancy": expectancy([c["net"] for _, c in costed]),
        "by_side": {k: _sum(v) for k, v in by_side.items()},
        "by_exit": {k: _sum(v) for k, v in by_exit.items()},
    }
