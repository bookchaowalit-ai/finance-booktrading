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
// cancelled. book puts a fill into the position, save stores that.
func (s *BotServiceImpl) followLost(ctx context.Context, symbol string, lost []*gridPendingOrder, now time.Time, ex gridExchange, proof *buyProof, book func(*gridPendingOrder, float64), save func() error) (left []*gridPendingOrder) {
	for _, order := range lost {
		if ctx.Err() != nil {
			left = append(left, order)
			continue
		}
		if !order.booked && !s.findLost(ctx, symbol, order, now, ex, proof, book) {
			left = append(left, order)
			continue
		}
		if err := save(); err != nil {
			order.booked = true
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

// findLost looks for one lost buy and reports whether it is settled.
func (s *BotServiceImpl) findLost(ctx context.Context, symbol string, order *gridPendingOrder, now time.Time, ex gridExchange, proof *buyProof, book func(*gridPendingOrder, float64)) bool {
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
			if err := ex.cancel(ctx, order.provider, order.clientOrderID, order.submittedAt); err != nil {
				logger.Warn("Lost buy found open, cancel failed", "symbol", symbol, "clientOrderId", order.clientOrderID, "error", err)
			}
		}
		return false
	}
	quantity := order.executedQty
	if report.state == gridOrderFilled && quantity <= 0 {
		quantity = order.quantity
	}
	message, level := "ended without a fill", "info"
	if quantity > 0 {
		book(order, quantity)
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

// onOneExchange splits lost into those whose coins can join a position held on
// provider ("" = none held), and the others: they wait until that is closed.
func onOneExchange(lost []*gridPendingOrder, provider string) (mine, others []*gridPendingOrder) {
	for _, order := range lost {
		if provider == "" || order.provider == provider {
			mine = append(mine, order)
		} else {
			others = append(others, order)
		}
	}
	return mine, others
}

func (s *BotServiceImpl) followLostGrid(ctx context.Context, grid gridParams, book *gridBook, ex gridExchange) {
	if len(book.lost) == 0 {
		return
	}
	mine, others := onOneExchange(book.lost, book.holdingProvider())
	left := s.followLost(ctx, grid.symbol, mine, book.now(), ex, book.heldProof(), func(order *gridPendingOrder, quantity float64) {
		s.recordGridFill(grid, book, order, quantity)
		if book.exiting == "" && book.stoppedBy != "" {
			// It was bought before the stop that closed the rest.
			book.exiting, book.exitRetryAt = book.stoppedBy, time.Time{}
		}
	}, func() error { return s.saveGrid(grid.symbol, book, book.pending) })
	book.lost = append(left, others...)
}

func (s *BotServiceImpl) followLostAuto(ctx context.Context, orders *signalOrderBook, symbol string, ex gridExchange) {
	held, provider, proof := false, "", (*buyProof)(nil)
	if p := orders.pending[symbol]; p != nil && p.side == "BUY" {
		provider = p.provider // its fill makes the position
	}
	s.runningMu.RLock()
	if pos := s.positions[symbol]; pos != nil {
		known := pos.proof
		held, provider, proof = true, pos.provider, &known
	}
	s.runningMu.RUnlock()
	mine, others := onOneExchange(orders.lost[symbol], provider)
	left := s.followLost(ctx, symbol, mine, orders.now(), ex, proof, func(order *gridPendingOrder, quantity float64) {
		if held {
			order.stopReason = "" // the stop of an earlier position must not sell this one
		}
		s.recordSignalFill(ctx, orders, symbol, order, quantity)
		held = true
	}, func() error { return s.saveAuto(symbol, orders.pending[symbol]) })
	if left = append(left, others...); len(left) == 0 {
		delete(orders.lost, symbol)
	} else {
		orders.lost[symbol] = left
	}
}
