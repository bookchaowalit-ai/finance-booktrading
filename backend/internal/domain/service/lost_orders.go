package service

import (
	"context"
	"fmt"
	"time"

	"trading-bot-system/backend/internal/domain/model"
	"trading-bot-system/backend/internal/logger"
)

// A buy that got no answer, was cancelled and is not shown by the exchange is
// given up, so that the coins that are known can be protected (see giveUp). It
// may have bought some all the same, and the exchange can show that late. The
// run goes on looking for it: what it bought joins the position, and so its
// exit rule.

// lostRetry is how long a lost buy is left before it is looked for again.
const lostRetry = 30 * time.Second

// followLost looks for lost buys once and returns those to go on with. An open one is
// cancelled. provider is where the position is held ("" = none): the coins of
// another exchange cannot join it and wait until it is closed. home proves its
// account. book puts a fill
// into the position, save stores that.
func (s *BotServiceImpl) followLost(ctx context.Context, symbol, provider string, home buyProof, lost []*gridPendingOrder, now time.Time, ex gridExchange, proof *buyProof, book func(*gridPendingOrder, float64), save func() error) (left []*gridPendingOrder) {
	// Nor can coins of another account of that exchange.
	otherAccount := provider != "" && !sameKeys(ex, provider, home)
	for _, order := range lost {
		if ctx.Err() != nil {
			left = append(left, order)
			continue
		}
		joins := provider == "" || order.provider == provider && !otherAccount
		if !order.booked && !s.findLost(ctx, symbol, order, now, ex, proof, joins, book) {
			left = append(left, order)
			continue
		}
		if order.booked {
			provider = order.provider
		}
		if err := save(); err != nil {
			left = append(left, order) // its record goes when the fill is stored, not before
			continue
		}
		s.tradedMu.Lock()
		delete(s.unresolved, order.clientOrderID)
		s.tradedMu.Unlock()
		s.settleSubmission(symbol, order, false)
	}
	return left
}

// findLost looks for one lost buy and reports whether it is settled. One that is open is
// cancelled wherever it is; a fill that cannot join the position is left for later.
func (s *BotServiceImpl) findLost(ctx context.Context, symbol string, order *gridPendingOrder, now time.Time, ex gridExchange, proof *buyProof, joins bool, book func(*gridPendingOrder, float64)) bool {
	if now.Sub(order.lookedAt) < lostRetry {
		return false
	}
	order.lookedAt = now
	lookupCtx, cancel := context.WithTimeout(ctx, autoLookupTimeout)
	report, err := s.lookupOrder(lookupCtx, ex, symbol, order, proof)
	cancel()
	if err != nil || report.state == gridOrderNotFound {
		return false // it stays on record; a question to the user is in the status
	}
	order.note(report)
	if report.state == gridOrderOpen {
		order.unknown = false
		order.lookedAt = time.Time{} // the next tick reads how it ended
		if order.cancelRequestedAt.IsZero() || now.Sub(order.cancelRequestedAt) >= exitRetryDelay {
			order.cancelRequestedAt = now
			// With the ID the lookup learned: a cancel can rename the order.
			s.settleSubmission(symbol, order, true)
			if err := ex.cancel(ctx, order.provider, order.clientOrderID, order.submittedAt); err != nil {
				logger.Warn("Lost buy found open, cancel failed", "symbol", symbol, "clientOrderId", order.clientOrderID, "error", err)
			}
		}
		return false
	}
	quantity := order.executedQty
	if report.state == gridOrderFilled && report.executedQty <= 0 {
		quantity = order.quantity
	}
	if quantity > 0 && !joins {
		return false
	}
	message, level := "ended without a fill", "info"
	if quantity > 0 {
		book(order, quantity)
		order.booked = true
		message, level = fmt.Sprintf("had bought %.8f; the exit rules watch those coins now", quantity), "warning"
	}
	logger.Warn("Lost buy found", "symbol", symbol, "clientOrderId", order.clientOrderID, "quantity", quantity)
	s.broadcaster.BroadcastBotActivity(&model.BotActivity{
		Timestamp: time.Now(),
		Activity:  "RECONCILING",
		Symbol:    symbol,
		Message:   fmt.Sprintf("The buy %s that was given up is found: it %s", order.clientOrderID, message),
		Level:     level,
	})
	return true
}

func (s *BotServiceImpl) followLostGrid(ctx context.Context, grid gridParams, book *gridBook, ex gridExchange) {
	if len(book.lost) == 0 {
		return
	}
	home := book.proof
	if p := book.pending; book.position <= positionEpsilon && p != nil && p.side == "BUY" {
		home = proofOf(p) // its fill makes the position
	}
	book.lost = s.followLost(ctx, grid.symbol, book.holdingProvider(), home, book.lost, book.now(), ex, book.heldProof(), func(order *gridPendingOrder, quantity float64) {
		s.recordGridFill(grid, book, order, quantity)
		if book.exiting == "" && book.stoppedBy != "" {
			// It was bought before the stop that closed the rest.
			book.exiting, book.exitRetryAt = book.stoppedBy, time.Time{}
		}
	}, func() error { return s.saveGrid(grid.symbol, book, book.pending) })
}

func (s *BotServiceImpl) followLostAuto(ctx context.Context, orders *signalOrderBook, symbol string, ex gridExchange) {
	held, provider, proof := false, "", (*buyProof)(nil)
	var home buyProof
	if p := orders.pending[symbol]; p != nil && p.side == "BUY" {
		provider, home = p.provider, proofOf(p) // its fill makes the position
	}
	s.runningMu.RLock()
	if pos := s.positions[symbol]; pos != nil {
		known := pos.proof
		held, provider, proof, home = true, pos.provider, &known, known
	}
	s.runningMu.RUnlock()
	left := s.followLost(ctx, symbol, provider, home, orders.lost[symbol], orders.now(), ex, proof, func(order *gridPendingOrder, quantity float64) {
		if held {
			order.stopReason = "" // the stop of an earlier position must not sell this one
		}
		s.recordSignalFill(ctx, orders, symbol, order, quantity)
		held = true
	}, func() error { return s.saveAuto(symbol, orders.pending[symbol]) })
	if len(left) == 0 {
		delete(orders.lost, symbol)
	} else {
		orders.lost[symbol] = left
	}
}
