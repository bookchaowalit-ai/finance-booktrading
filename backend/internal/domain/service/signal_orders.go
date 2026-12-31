package service

import (
	"context"
	"errors"
	"fmt"
	"math"
	"strconv"
	"strings"
	"time"

	"trading-bot-system/backend/internal/adapter/exchange"
	"trading-bot-system/backend/internal/domain/model"
	"trading-bot-system/backend/internal/logger"
)

// Signal / auto order reconciliation.
//
// Signal and auto orders reuse the grid's rules (see grid_orders.go): every
// order carries a client order ID, an order whose outcome is unknown or that
// is accepted but not filled becomes the symbol's pending order, and while a
// symbol has a pending order no other order is placed for it. Each later
// signal or stop-loss/take-profit check for that symbol looks the order up
// first. This matters most for exits: a timed-out SELL is never re-sent
// blindly, so a position cannot be sold twice.

// signalOrderBook holds the pending signal/auto orders of one run. It is
// owned by the run's loop goroutine and needs no locking.
type signalOrderBook struct {
	pending map[string]*gridPendingOrder // symbol -> pending order
	runID   string
	seq     int
	now     func() time.Time
	// rules is the last exit rule read per symbol; exitRetryAt is when a
	// refused exit may be tried again.
	rules       map[string]model.StopLossTakeProfit
	exitRetryAt map[string]time.Time
	lost        map[string][]*gridPendingOrder // see followLost
}

func newSignalOrderBook() *signalOrderBook {
	return &signalOrderBook{
		pending: make(map[string]*gridPendingOrder),
		runID:   strconv.FormatInt(time.Now().UnixNano(), 36),
		now:     time.Now,

		rules:       make(map[string]model.StopLossTakeProfit),
		exitRetryAt: make(map[string]time.Time),
		lost:        make(map[string][]*gridPendingOrder),
	}
}

func (b *signalOrderBook) nextClientOrderID() string {
	b.seq++
	return fmt.Sprintf("sig-%s-%d", b.runID, b.seq)
}

// signalTradeStep submits one signal-driven order and records it. A failed
// order is not a trade: it is reported as ORDER_FAILED, is not counted in
// tradesCount/TotalTrades, is never relabelled as a "PAPER" fill, and does not
// open an auto-mode position. An order with an unknown outcome, or one that
// is open but not filled, is kept pending and reconciled on the next call for
// the same symbol. It reports whether an order of this side filled.
func (s *BotServiceImpl) signalTradeStep(ctx context.Context, book *signalOrderBook, symbol, side string, quantity, currentPrice float64, ex gridExchange) bool {
	if ctx.Err() != nil {
		return false
	}

	pending := book.pending[symbol]
	if pending != nil {
		filledSide, final := s.reconcileSignalOrder(ctx, book, symbol, pending, ex)
		if !final {
			return false
		}
		if filledSide == side {
			// The earlier order already did what this call asks for.
			return true
		}
		if ctx.Err() != nil {
			return false
		}
	}

	// An auto SELL closes the tracked position, which can be more (a buy that
	// filled below its limit) or less (a partial exit) than the configured
	// quantity. A position an exit rule is closing is left to autoExitStep: a
	// buy would add to it, and a limit sell would block the market exit. The
	// lookup above may just have created one.
	position, fees, latched, provider, proof := 0.0, 0.0, false, "", buyProof{}
	s.runningMu.RLock()
	auto := s.botMode == model.BotModeAuto
	if pos := s.positions[symbol]; auto && pos != nil {
		position, fees, latched, provider, proof = pos.quantity, pos.fees, pos.exiting != "", pos.provider, pos.proof
	}
	s.runningMu.RUnlock()
	if latched {
		return false
	}
	if pending != nil && pending.side == "SELL" && side == "SELL" && auto && position <= positionEpsilon {
		return false // that order just sold all there was to sell
	}
	selected := ex.currentProvider() // read once: the check and the order must agree
	if side == "BUY" {
		// One position is on one exchange: a buy on another would be sold,
		// later, on the first.
		if position > positionEpsilon && provider != "" && provider != selected {
			s.broadcaster.BroadcastBotActivity(&model.BotActivity{
				Timestamp: time.Now(),
				Activity:  "WAITING",
				Symbol:    symbol,
				Message:   fmt.Sprintf("Position is held on %s; no buy on %s until it is closed (exit rules still apply)", provider, selected),
				Level:     "warning",
			})
			return false
		}
		// Like the grid: nothing is bought while it is not known how the user
		// wants it protected.
		if auto && !s.exitRuleKnown(ctx, book, symbol) {
			s.broadcaster.BroadcastBotActivity(&model.BotActivity{
				Timestamp: time.Now(),
				Activity:  "WAITING",
				Symbol:    symbol,
				Message:   "The stop-loss settings cannot be read; nothing is bought until they can",
				Level:     "warning",
			})
			return false
		}
		provider = ""
	}
	if provider == "" {
		provider = selected
	}
	dust := 0.0
	if side == "SELL" && position > 0 {
		// The size below is that of the account in use.
		if !s.confirmAccount(ctx, symbol, provider, &proof, ex) {
			return false
		}
		var missing float64
		quantity, dust, missing = exitSize(ctx, ex, provider, symbol, position, fees, currentPrice <= 0)
		position -= s.dropMissing(ex, book, symbol, missing, dust)
		if quantity <= 0 {
			s.reportNothingSellable(symbol, "SELL signal", position)
			if exitClosed(position-fees, dust) {
				s.runningMu.Lock()
				delete(s.positions, symbol)
				s.runningMu.Unlock()
			}
			return false
		}
	}

	return s.submitSignalOrder(ctx, book, symbol, &gridPendingOrder{
		clientOrderID: book.nextClientOrderID(),
		side:          side,
		quantity:      quantity,
		price:         currentPrice,
		submittedAt:   book.now(),
		provider:      provider,
		dust:          dust,
	}, ex)
}

// submitSignalOrder records and submits one order and applies the answer. It
// reports whether the order filled.
func (s *BotServiceImpl) submitSignalOrder(ctx context.Context, book *signalOrderBook, symbol string, order *gridPendingOrder, ex gridExchange) bool {
	var proof *buyProof
	s.runningMu.RLock()
	pos := s.positions[symbol]
	if pos != nil && pos.quantity > positionEpsilon {
		known := pos.proof
		proof = &known
	}
	s.runningMu.RUnlock()
	if !s.useAccount(ctx, symbol, order, proof, ex) {
		return false
	}
	if proof != nil {
		s.runningMu.Lock()
		pos.proof = *proof
		s.runningMu.Unlock()
	}
	side, quantity, currentPrice := order.side, order.quantity, order.price
	order.unknown = true // until the exchange answers
	err := s.noteSubmission(ctx, symbol, order)
	if err == nil {
		if err = s.saveAuto(symbol, order); err != nil {
			s.settleSubmission(symbol, order, false) // not sent
		}
	}
	if err != nil {
		logger.Warn("Signal trade order not placed", "symbol", symbol, "side", side, "error", err)
		s.broadcaster.BroadcastBotActivity(&model.BotActivity{
			Timestamp: time.Now(),
			Activity:  "ORDER_FAILED",
			Symbol:    symbol,
			Message:   fmt.Sprintf("Signal %s %.4f @ %.2f not placed: %v", side, quantity, currentPrice, err),
			Level:     "error",
		})
		return false
	}
	report, orderErr := ex.place(ctx, order.provider, order.clientOrderID, side, quantity, order.placePrice())
	order.provider = report.provider
	open := stillOpen(report, orderErr)
	if open {
		s.settleSubmission(symbol, order, true)
	}
	defer func() {
		// The record goes when the fill is stored, not before.
		if err := s.saveAuto(symbol, book.pending[symbol]); err == nil && !open {
			s.settleSubmission(symbol, order, false)
		}
	}()
	if orderErr != nil {
		if exchange.IsOrderStateUnknown(orderErr) {
			book.pending[symbol] = order
			logger.Warn("Signal order outcome unknown; reconciling before any retry", "symbol", symbol, "side", side, "clientOrderId", order.clientOrderID, "error", orderErr)
			s.broadcaster.BroadcastBotActivity(&model.BotActivity{
				Timestamp: time.Now(),
				Activity:  "ORDER_UNKNOWN",
				Symbol:    symbol,
				Message:   fmt.Sprintf("Signal %s %.4f @ %.2f outcome unknown (%s); checking the exchange before any retry: %v", side, quantity, currentPrice, order.clientOrderID, orderErr),
				Level:     "warning",
			})
			return false
		}
		logger.Warn("Signal trade order failed", "symbol", symbol, "side", side, "error", orderErr)
		s.broadcaster.BroadcastBotActivity(&model.BotActivity{
			Timestamp: time.Now(),
			Activity:  "ORDER_FAILED",
			Symbol:    symbol,
			Message:   fmt.Sprintf("Signal %s %.4f @ %.2f failed: %v", side, quantity, currentPrice, orderErr),
			Level:     "error",
		})
		return false
	}
	filledSide, _ := s.applySignalReport(ctx, book, symbol, order, report)
	return filledSide == side
}

// reconcileSignalOrder looks a pending order up and applies the answer. It
// never submits an order. final is false while the order is still pending.
func (s *BotServiceImpl) reconcileSignalOrder(ctx context.Context, book *signalOrderBook, symbol string, order *gridPendingOrder, ex gridExchange) (filledSide string, final bool) {
	// The limit is for the lookup only: what it finds must still be booked.
	lookupCtx, cancel := context.WithTimeout(ctx, autoLookupTimeout)
	var proof *buyProof
	s.runningMu.RLock()
	if pos := s.positions[symbol]; pos != nil {
		known := pos.proof
		proof = &known
	}
	s.runningMu.RUnlock()
	report, err := s.lookupOrder(lookupCtx, ex, symbol, order, proof)
	cancel()
	if err != nil {
		order.missingSince = time.Time{} // only answers in a row count
		level := "warning"
		if errors.Is(err, errOrderUnsure) {
			level = "error"
		}
		logger.Warn("Signal order reconciliation failed", "symbol", symbol, "clientOrderId", order.clientOrderID, "error", err)
		s.broadcaster.BroadcastBotActivity(&model.BotActivity{
			Timestamp: time.Now(),
			Activity:  "RECONCILING",
			Symbol:    symbol,
			Message:   fmt.Sprintf("Signal %s %s pending; no new order for %s until it is reconciled: %v", order.side, order.clientOrderID, symbol, err),
			Level:     level,
		})
		return "", false
	}
	filledSide, final = s.applySignalReport(ctx, book, symbol, order, report)
	if final && s.saveAuto(symbol, book.pending[symbol]) == nil {
		s.endSubmission(symbol, order)
	}
	if !final && report.state == gridOrderOpen {
		s.cancelStaleSignalOrder(ctx, book, symbol, order, ex)
	}
	return filledSide, final
}

// applySignalReport applies one order report. It returns the side that
// fully filled ("" otherwise) and whether the order is final.
func (s *BotServiceImpl) applySignalReport(ctx context.Context, book *signalOrderBook, symbol string, order *gridPendingOrder, report gridOrderReport) (string, bool) {
	order.note(report)
	switch report.state {
	case gridOrderFilled:
		delete(book.pending, symbol)
		qty := report.executedQty
		if qty <= 0 {
			qty = order.quantity
		}
		s.recordSignalFill(ctx, book, symbol, order, qty)
		return order.side, true

	case gridOrderDone:
		delete(book.pending, symbol)
		if report.executedQty > 0 {
			s.recordSignalFill(ctx, book, symbol, order, report.executedQty)
			if report.executedQty+positionEpsilon >= order.quantity {
				return order.side, true
			}
			return "", true
		}
		s.broadcaster.BroadcastBotActivity(&model.BotActivity{
			Timestamp: time.Now(),
			Activity:  "ORDER_FAILED",
			Symbol:    symbol,
			Message:   fmt.Sprintf("Signal %s %s ended without a fill", order.side, order.clientOrderID),
			Level:     "warning",
		})
		return "", true

	case gridOrderNotFound:
		if !order.gone(book.now()) {
			return "", false
		}
		delete(book.pending, symbol)
		if order.executedQty > 0 { // reported before it went missing
			s.recordSignalFill(ctx, book, symbol, order, order.executedQty)
			return "", true
		}
		message, level := order.giveUp()
		if order.lost {
			s.runningMu.RLock()
			if pos := s.positions[symbol]; pos != nil && order.stopReason == "" {
				order.stopReason = pos.exiting
			}
			s.runningMu.RUnlock()
			book.lost[symbol] = append(book.lost[symbol], order)
		}
		s.broadcaster.BroadcastBotActivity(&model.BotActivity{
			Timestamp: time.Now(),
			Activity:  "ORDER_FAILED",
			Symbol:    symbol,
			Message:   fmt.Sprintf("Signal %s %s %s", order.side, order.clientOrderID, message),
			Level:     level,
		})
		return "", true

	default: // gridOrderOpen
		order.unknown, order.missingSince = false, time.Time{}
		book.pending[symbol] = order
		s.broadcaster.BroadcastBotActivity(&model.BotActivity{
			Timestamp: time.Now(),
			Activity:  "ORDER_OPEN",
			Symbol:    symbol,
			Message:   fmt.Sprintf("Signal %s %s is open on the exchange (executed %.8f); waiting for it to fill", order.side, order.clientOrderID, report.executedQty),
			Level:     "info",
		})
		return "", false
	}
}

// cancelStaleSignalOrder cancels an accepted signal order that has been open
// longer than gridOrderMaxAge. It stays pending until a lookup reports it
// final.
func (s *BotServiceImpl) cancelStaleSignalOrder(ctx context.Context, book *signalOrderBook, symbol string, order *gridPendingOrder, ex gridExchange) {
	now := book.now()
	if now.Sub(order.submittedAt) < gridOrderMaxAge && !order.cancelNow {
		return
	}
	if !order.cancelRequestedAt.IsZero() && now.Sub(order.cancelRequestedAt) < order.cancelRetry() {
		return
	}
	order.cancelRequestedAt = now
	s.noteCancel(symbol, order)
	if !order.mayCancel(s.saveAuto(symbol, order), now) {
		order.cancelRequestedAt = time.Time{} // see cancelStaleGridOrder
		return
	}
	activity, level, msg := "ORDER_CANCELING", "info", "cancel requested"
	if err := ex.cancel(ctx, order.provider, order.clientOrderID, order.submittedAt); err != nil {
		activity, level, msg = "RECONCILING", "warning", fmt.Sprintf("cancel failed, will retry: %v", err)
	}
	s.broadcaster.BroadcastBotActivity(&model.BotActivity{
		Timestamp: time.Now(),
		Activity:  activity,
		Symbol:    symbol,
		Message:   fmt.Sprintf("Signal %s %s open for %s; %s", order.side, order.clientOrderID, now.Sub(order.submittedAt).Round(time.Second), msg),
		Level:     level,
	})
}

// recordSignalFill counts a confirmed fill and updates the auto position.
func (s *BotServiceImpl) recordSignalFill(ctx context.Context, book *signalOrderBook, symbol string, order *gridPendingOrder, qty float64) {
	side, price := order.side, order.fillPrice()
	tradeType := fmt.Sprintf("SIGNAL_%s", side)
	s.broadcaster.BroadcastTradeNotification(&model.TradeNotification{
		ID:        fmt.Sprintf("signal_trade_%d", time.Now().UnixMilli()),
		Symbol:    model.TradeSymbol(symbol),
		Side:      model.OrderSide(side),
		Quantity:  qty,
		Price:     price,
		Total:     qty * price,
		Type:      tradeType,
		Timestamp: time.Now(),
		Message:   fmt.Sprintf("[%s] %s %.4f @ %.2f", strings.ToUpper(tradeType), side, qty, price),
	})

	stoppedBuy := 0.0
	defer func() { s.reportUnwatched(symbol, stoppedBuy) }() // after the unlock
	s.runningMu.Lock()
	defer s.runningMu.Unlock()
	if s.botMode == model.BotModeAuto && ctx.Err() != nil && side == "BUY" {
		stoppedBuy = qty // Stop has read the positions already
	}
	if s.botMode == model.BotModeAuto && ctx.Err() == nil {
		pos := s.positions[symbol]
		switch {
		case side == "BUY" && pos == nil:
			s.positions[symbol] = &positionInfo{entryPrice: price, quantity: qty, entryTime: time.Now(), provider: order.provider, peakPrice: order.peak, exiting: order.stopReason, fees: order.baseFee, proof: proofOf(order), boughtAt: book.now()}
		case side == "BUY":
			pos.entryPrice = (pos.entryPrice*pos.quantity + price*qty) / (pos.quantity + qty)
			pos.quantity += qty
			pos.fees += order.baseFee
			pos.proof, pos.boughtAt = proofOf(order), book.now()
			pos.peakPrice = math.Max(pos.peakPrice, order.peak)
			if pos.exiting == "" {
				pos.exiting = order.stopReason // triggered while the buy was open
			}
		case side == "SELL" && pos != nil:
			pos.quantity -= qty
			if exitClosed(pos.quantity-pos.fees, order.dust) {
				delete(s.positions, symbol)
			}
			delete(book.exitRetryAt, symbol)
		}
	}
	s.tradesCount++
	if s.botMode == model.BotModeSignal || s.botMode == model.BotModeAuto {
		s.botStatus.TotalTrades = s.tradesCount
	}
}
