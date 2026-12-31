package service

import (
	"context"
	"errors"
	"fmt"
	"math"
	"time"

	"trading-bot-system/backend/internal/adapter/exchange"
	"trading-bot-system/backend/internal/adapter/exchange/bitkub"
	"trading-bot-system/backend/internal/config"
	"trading-bot-system/backend/internal/domain/model"
	"trading-bot-system/backend/internal/logger"
)

// Grid order reconciliation.
//
// An order submission can time out after the exchange accepted it. Treating
// that as a failure and re-arming the level would double-submit. Instead:
//
//   - every grid order carries a client order ID;
//   - a submission whose outcome is unknown (timeout, transport error, 5xx,
//     unparsable 200) becomes the book's pending order;
//   - an accepted order that is not filled yet (NEW / PARTIALLY_FILLED) is
//     pending too;
//   - while an order is pending the grid places nothing. Each tick looks the
//     order up by client order ID first: FILLED records the fill,
//     CANCELED/EXPIRED/REJECTED records any partial fill and clears it, and
//     "not found" clears it only after gridUnknownGrace, because a request
//     that is still in flight can be unknown to the exchange for a moment;
//   - if the exchange cannot look orders up, the order stays pending and the
//     grid stops placing orders until an operator reconciles and restarts it.
//     Binance and Binance TH look up by client order ID; Bitkub scans open
//     orders and the fills made since submission (it has no direct query), and
//     a lookup it cannot decide keeps the order pending.

// gridOrderMaxAge is how long an accepted grid order may stay open before
// the grid cancels it. While it is open the grid places nothing, so a limit
// order the market has moved away from would otherwise block the grid. The
// cancel is only a request: the order stays pending until a lookup reports
// it final, so a fill that races the cancel is still recorded.
const gridOrderMaxAge = 15 * time.Minute

// gridCancelRetry is the minimum time between two cancel requests for the
// same order.
const gridCancelRetry = time.Minute

// gridUnknownGrace is how long an unknown order must be absent from the
// exchange before the grid treats it as never placed.
const gridUnknownGrace = 60 * time.Second

type gridOrderState int

const (
	gridOrderOpen     gridOrderState = iota // accepted, not final
	gridOrderFilled                         // fully filled
	gridOrderDone                           // final without a full fill
	gridOrderNotFound                       // the exchange has no such order
)

// gridOrderReport is the grid's view of one order.
type gridOrderReport struct {
	state       gridOrderState
	executedQty float64
	// avgPrice is the average fill price, 0 when the exchange did not say.
	avgPrice float64
	// baseFee is how much of a final buy the exchange kept as its fee.
	baseFee float64
	// provider is the exchange place sent the order to, also set with an
	// unknown-outcome error; "" means the current provider.
	provider string
}

// gridExchange is what the grid needs from an exchange.
type gridExchange interface {
	// place submits an order. An error for which exchange.IsOrderStateUnknown
	// is true means the order may exist.
	// provider is the exchange to place on, read with currentProvider and
	// recorded first ("" = whatever is current then).
	place(ctx context.Context, provider, clientOrderID, side string, quantity, price float64) (gridOrderReport, error)
	// currentProvider is the exchange an order placed now would go to.
	currentProvider() string
	// lookup returns the state of an order by client order ID. submittedAt
	// bounds the search on exchanges that cannot query by client order ID.
	// provider is the exchange the order went to ("" = current provider).
	lookup(ctx context.Context, provider, clientOrderID string, submittedAt time.Time) (gridOrderReport, error)
	// cancel requests the cancellation of an open order. A nil error does
	// not mean it is final; the next lookup tells.
	cancel(ctx context.Context, provider, clientOrderID string, submittedAt time.Time) error
}

// gridPendingOrder is an order whose outcome is not final yet.
type gridPendingOrder struct {
	clientOrderID string
	side          string
	level         int
	quantity      float64
	price         float64
	submittedAt   time.Time
	// provider is the exchange the order went to; lookups and cancels go
	// there even after a provider switch.
	provider string
	// unknown is true while the exchange has never confirmed the order.
	unknown bool
	// missingSince is when lookups began to find nothing, zero while they do.
	missingSince time.Time
	// cancelRequestedAt is when the grid last asked to cancel the order.
	cancelRequestedAt time.Time
	// cancelNow asks for the cancel without waiting for gridOrderMaxAge.
	cancelNow bool
	// cancelUnsure is set once a cancel was asked for: Binance TH gives a
	// cancelled order another ID, so to a later run a miss proves nothing.
	cancelUnsure bool
	// lost: a buy given up after its cancel, see giveUp. lookedAt is when it was
	// last looked for, booked that its fill is in the position but not stored yet.
	lost     bool
	lookedAt time.Time
	booked   bool
	// unstoredSince is since when the cancel could not be stored.
	unstoredSince time.Time
	// exit marks a stop-loss/take-profit order: it is sent as a MARKET order
	// (price is only the last price seen, for the record). dust is the
	// smallest quantity the exchange sells: a rest below it is written off.
	exit bool
	dust float64
	// executedQty and avgPrice are the latest the exchange reported.
	executedQty float64
	avgPrice    float64
	// baseFee is the fee of the executed quantity, once the order is final.
	baseFee float64
	// avgQty is the executed quantity avgPrice was reported for.
	avgQty float64
	// stopReason is the exit rule that triggered on a partly filled auto buy.
	stopReason string
	peak       float64
}

// note keeps what a report says about the fill so far. A fill never shrinks: a
// report with less than was seen before is an old one.
func (o *gridPendingOrder) note(report gridOrderReport) {
	if report.executedQty < o.executedQty {
		return
	}
	if report.executedQty > 0 {
		o.executedQty, o.baseFee = report.executedQty, report.baseFee
	}
	if report.avgPrice > 0 && report.executedQty > 0 {
		o.avgPrice, o.avgQty = report.avgPrice, report.executedQty
	}
}

// seen reports whether the exchange is known to have had the order.
func (o *gridPendingOrder) seen() bool { return !o.unknown || o.executedQty > 0 }

// gone reports whether a lookup that finds nothing may be believed. An order
// the exchange never confirmed was never placed once gridUnknownGrace has
// passed. One it did confirm was there: it can leave the open orders before its
// fill shows in the history, so it must be missing for that long. So must a
// SELL: taken as never placed, it is sent again, and one late answer after a
// time without any must not sell twice. And so must an order a cancel was sent
// for: it may have been there, and what it filled can show late.
func (o *gridPendingOrder) gone(now time.Time) bool {
	if o.missingSince.IsZero() {
		o.missingSince = now
	}
	since := o.submittedAt
	if !o.unknown || o.side == "SELL" || o.cancelUnsure {
		since = o.missingSince
	}
	return now.Sub(since) >= gridUnknownGrace
}

// giveUp ends the wait for an order the exchange does not show, and returns what to
// tell the user. A buy that got no answer and was then cancelled may have filled
// in part. Waiting for it would hold up the stop of the coins that are known, so
// the bot goes on, but its record stays: the kill switch does not report the bot
// as contained, and the next start asks the user about it. Until then the run
// goes on looking for it, see followLost.
func (o *gridPendingOrder) giveUp() (message, level string) {
	if o.side == "BUY" && o.unknown && o.cancelUnsure {
		o.lost = true
		return "got no answer, was cancelled and is not shown by the exchange. It may have bought a part of " +
			fmt.Sprintf("%.8f", o.quantity) + ": the bot goes on looking for it, but no stop-loss watches those coins until it is found. Check the exchange", "error"
	}
	return "was not found on the exchange", "warning"
}

// fillPrice is what the fill really cost, or the submitted price when the
// exchange did not say. Quantity filled since the last reported average is
// estimated at the submitted price.
func (o *gridPendingOrder) fillPrice() float64 {
	if o.avgPrice <= 0 {
		return o.price
	}
	if o.executedQty > o.avgQty {
		return (o.avgPrice*o.avgQty + o.price*(o.executedQty-o.avgQty)) / o.executedQty
	}
	return o.avgPrice
}

// placePrice is the price to submit with; 0 makes it a MARKET order.
func (o *gridPendingOrder) placePrice() float64 {
	if o.exit {
		return 0
	}
	return o.price
}

// cancelRetry is the minimum time between two cancel requests: short when an
// exit waits for it.
func (o *gridPendingOrder) cancelRetry() time.Duration {
	if o.cancelNow {
		return exitRetryDelay
	}
	return gridCancelRetry
}

// cancelUnstored is how long the cancel of a buy waits to be stored first.
const cancelUnstored = 30 * time.Second

// mayCancel reports whether the cancel can be sent, given the outcome of storing
// it. The stop that asks for it must survive a crash, so it is stored first and
// tried again on the next tick. A buy does not wait for ever: left open it adds
// to the position.
func (o *gridPendingOrder) mayCancel(saveErr error, now time.Time) bool {
	if saveErr == nil {
		o.unstoredSince = time.Time{}
		return true
	}
	if o.unstoredSince.IsZero() {
		o.unstoredSince = now
	}
	return o.side == "BUY" && now.Sub(o.unstoredSince) >= cancelUnstored
}

// exitCancels reports whether an exit cancels the open order without knowing its
// state. A buy that got no answer may be open and add coins while the price falls.
func (o *gridPendingOrder) exitCancels() bool { return !o.unknown || o.side == "BUY" }

// nextClientOrderID returns a new client order ID for this run.
func (b *gridBook) nextClientOrderID() string {
	b.seq++
	return fmt.Sprintf("grid-%s-%d", b.runID, b.seq)
}

// gridStateFromStatus maps an exchange order status to a grid order state.
// Unrecognised statuses are treated as open so the order stays pending.
func gridStateFromStatus(status string) gridOrderState {
	switch status {
	case "FILLED":
		return gridOrderFilled
	case "CANCELED", "CANCELLED", "EXPIRED", "EXPIRED_IN_MATCH", "REJECTED":
		return gridOrderDone
	default:
		return gridOrderOpen
	}
}

// gridStep runs one tick. It reconciles a pending order first; only when no
// order is pending does it decide and (at most once) submit a new order. It
// returns the side that was filled this tick, or "".
func (s *BotServiceImpl) gridStep(ctx context.Context, grid gridParams, book *gridBook, currentPrice float64, ex gridExchange) string {
	if order := book.pending; order != nil {
		order.cancelNow = book.exiting != "" && !order.exit
		before, costBefore := book.held()
		peakBefore := book.peak // a fill found below raises it
		filled := s.reconcileGridOrder(ctx, grid, book, ex)
		// The price was read before the lookup, so it says nothing about coins
		// the lookup just found: those wait for the next price. The coins held
		// before can have hit their stop at it.
		if held, _ := book.held(); held <= before+positionEpsilon {
			s.watchExit(grid.symbol, book, currentPrice)
		} else if before > positionEpsilon && currentPrice > 0 && book.exiting == "" {
			book.peak = math.Max(book.peak, currentPrice) // seen while coins were held
			entry := costBefore / before
			reason := book.exitReason(entry, math.Max(math.Max(peakBefore, entry), currentPrice), currentPrice)
			if reason != "" && reason != model.ExitTakeProfit {
				book.exiting = reason
				s.reportExit(grid.symbol, reason, entry, currentPrice)
			}
		}
		if book.pending == order && book.exiting != "" && !order.exit && order.exitCancels() {
			order.cancelNow = true // also when the lookup failed
			s.cancelStaleGridOrder(ctx, grid, book, order, ex)
		}
		return filled
	}
	s.watchExit(grid.symbol, book, currentPrice)
	if side, handled := s.gridExitStep(ctx, grid, book, currentPrice, ex); handled {
		return side
	}
	if currentPrice <= 0 {
		return "" // no price: nothing but an exit is placed
	}
	// Inventory stays on the exchange it was bought on. Trading on another one
	// would mix the two, and an exit would then sell the wrong coins.
	// Read once: the order below goes to the exchange checked here.
	selected := ex.currentProvider()
	if book.position > positionEpsilon && book.provider != "" && book.provider != selected {
		s.broadcaster.BroadcastBotActivity(&model.BotActivity{
			Timestamp: time.Now(),
			Activity:  "WAITING",
			Symbol:    grid.symbol,
			Message:   fmt.Sprintf("Position is held on %s; the grid waits until that exchange is selected again (exit rules still apply)", book.provider),
			Level:     "warning",
		})
		return ""
	}

	symbol := grid.symbol
	quantity := grid.quantity

	side, gridSize := gridAction(grid, currentPrice)
	if side == "" {
		// Waiting - price in middle of grid
		s.broadcaster.BroadcastBotActivity(&model.BotActivity{
			Timestamp: time.Now(),
			Activity:  "WAITING",
			Symbol:    symbol,
			Message:   fmt.Sprintf("Price: %.2f | Grid: %.2f | Range: %.2f-%.2f", currentPrice, gridSize, grid.lowerPrice, grid.upperPrice),
			Level:     "info",
		})
		return ""
	}

	level := gridLevel(grid, currentPrice)
	if ok, reason := book.check(side, level, quantity, currentPrice); !ok {
		logger.Info("Grid "+side+" skipped", "symbol", symbol, "price", currentPrice, "reason", reason)
		s.broadcaster.BroadcastBotActivity(&model.BotActivity{
			Timestamp: time.Now(),
			Activity:  "SKIPPED",
			Symbol:    symbol,
			Message:   fmt.Sprintf("Grid %s skipped at %.2f: %s", side, currentPrice, reason),
			Level:     "info",
		})
		return ""
	}

	clientOrderID := book.nextClientOrderID()
	logger.Info("Grid "+side+" signal", "symbol", symbol, "price", currentPrice, "qty", quantity, "level", level, "clientOrderId", clientOrderID)

	return s.submitGridOrder(ctx, grid, book, &gridPendingOrder{
		clientOrderID: clientOrderID,
		side:          side,
		level:         level,
		quantity:      quantity,
		price:         currentPrice,
		submittedAt:   book.now(),
		// Pinned before the record: the record names the exchange the
		// order goes to, even if the process dies mid-placement.
		provider: selected,
	}, ex)
}

// stillOpen reports whether the outcome of a submission is not final: its
// record stays until it is, so that a later run knows of it.
func stillOpen(report gridOrderReport, err error) bool {
	if err != nil {
		return exchange.IsOrderStateUnknown(err)
	}
	return report.state == gridOrderOpen
}

// submitGridOrder records and submits one order and applies the answer. It
// returns the side that was filled, or "".
func (s *BotServiceImpl) submitGridOrder(ctx context.Context, grid gridParams, book *gridBook, order *gridPendingOrder, ex gridExchange) string {
	if ctx.Err() != nil {
		return ""
	}
	var proof *buyProof
	if book.position > positionEpsilon {
		proof = &book.proof
	}
	if !s.useAccount(ctx, grid.symbol, order, proof, ex) {
		return ""
	}
	symbol, side, quantity, currentPrice, clientOrderID := grid.symbol, order.side, order.quantity, order.price, order.clientOrderID
	order.unknown = true // until the exchange answers
	err := s.noteSubmission(ctx, symbol, order)
	if err == nil {
		if err = s.saveGrid(symbol, book, order); err != nil {
			s.settleSubmission(symbol, order, false) // not sent
		}
	}
	if err != nil {
		logger.Warn("Grid order not placed", "symbol", symbol, "side", side, "error", err)
		s.broadcaster.BroadcastBotActivity(&model.BotActivity{
			Timestamp: time.Now(),
			Activity:  "ORDER_FAILED",
			Symbol:    symbol,
			Message:   fmt.Sprintf("Grid %s %.4f @ %.2f not placed: %v", side, quantity, currentPrice, err),
			Level:     "error",
		})
		return ""
	}
	report, orderErr := ex.place(ctx, order.provider, clientOrderID, side, quantity, order.placePrice())
	order.provider = report.provider
	open := stillOpen(report, orderErr)
	if open {
		s.settleSubmission(symbol, order, true)
	}
	defer func() {
		// The record goes when the fill is stored, not before.
		if err := s.saveGrid(symbol, book, book.pending); err == nil && !open {
			s.settleSubmission(symbol, order, false)
		}
	}()
	if orderErr != nil {
		if exchange.IsOrderStateUnknown(orderErr) {
			// The exchange may have accepted it: never re-send blindly.
			book.pending = order
			logger.Warn("Grid order outcome unknown; reconciling before any retry", "symbol", symbol, "side", side, "clientOrderId", clientOrderID, "error", orderErr)
			s.broadcaster.BroadcastBotActivity(&model.BotActivity{
				Timestamp: time.Now(),
				Activity:  "ORDER_UNKNOWN",
				Symbol:    symbol,
				Message:   fmt.Sprintf("Grid %s %.4f @ %.2f outcome unknown (%s); checking the exchange before any retry: %v", side, quantity, currentPrice, clientOrderID, orderErr),
				Level:     "warning",
			})
			return ""
		}
		// A rejected order is not a trade: do not count it, do not change
		// the book, and never relabel it as a paper fill.
		logger.Warn("Grid order failed", "symbol", symbol, "side", side, "error", orderErr)
		s.broadcaster.BroadcastBotActivity(&model.BotActivity{
			Timestamp: time.Now(),
			Activity:  "ORDER_FAILED",
			Symbol:    symbol,
			Message:   fmt.Sprintf("Grid %s %.4f @ %.2f failed: %v", side, quantity, currentPrice, orderErr),
			Level:     "error",
		})
		return ""
	}

	return s.applyGridReport(grid, book, order, report)
}

// reconcileGridOrder looks the pending order up and applies the answer. It
// never submits an order.
func (s *BotServiceImpl) reconcileGridOrder(ctx context.Context, grid gridParams, book *gridBook, ex gridExchange) string {
	order := book.pending
	if ctx.Err() != nil {
		return ""
	}
	report, err := s.lookupOrder(ctx, ex, grid.symbol, order, book.heldProof())
	if err != nil {
		order.missingSince = time.Time{} // only answers in a row count
		level, msg := "warning", "lookup failed, will retry"
		if errors.Is(err, exchange.ErrReconcileUnsupported) {
			level, msg = "error", "this exchange cannot look orders up; the grid is paused until the order is reconciled manually and the bot restarted"
		}
		if errors.Is(err, errOrderUnsure) {
			level = "error"
		}
		logger.Warn("Grid order reconciliation failed", "symbol", grid.symbol, "clientOrderId", order.clientOrderID, "error", err)
		s.broadcaster.BroadcastBotActivity(&model.BotActivity{
			Timestamp: time.Now(),
			Activity:  "RECONCILING",
			Symbol:    grid.symbol,
			Message:   fmt.Sprintf("Grid %s %s pending: %s: %v", order.side, order.clientOrderID, msg, err),
			Level:     level,
		})
		return ""
	}
	filled := s.applyGridReport(grid, book, order, report)
	if book.pending != order && s.saveGrid(grid.symbol, book, book.pending) == nil {
		s.endSubmission(grid.symbol, order)
	}
	if book.pending == order && report.state == gridOrderOpen {
		s.cancelStaleGridOrder(ctx, grid, book, order, ex)
	}
	return filled
}

// cancelStaleGridOrder requests the cancellation of an accepted order that
// has been open longer than gridOrderMaxAge. The order stays pending; the
// next lookup records any partial fill and frees the grid.
func (s *BotServiceImpl) cancelStaleGridOrder(ctx context.Context, grid gridParams, book *gridBook, order *gridPendingOrder, ex gridExchange) {
	now := book.now()
	if now.Sub(order.submittedAt) < gridOrderMaxAge && !order.cancelNow {
		return
	}
	if !order.cancelRequestedAt.IsZero() && now.Sub(order.cancelRequestedAt) < order.cancelRetry() {
		return
	}
	order.cancelRequestedAt = now
	s.noteCancel(grid.symbol, order)
	if !order.mayCancel(s.saveGrid(grid.symbol, book, order), now) {
		order.cancelRequestedAt = time.Time{}
		return
	}
	err := ex.cancel(ctx, order.provider, order.clientOrderID, order.submittedAt)
	if err != nil {
		logger.Warn("Grid stale order cancel failed", "symbol", grid.symbol, "clientOrderId", order.clientOrderID, "error", err)
		s.broadcaster.BroadcastBotActivity(&model.BotActivity{
			Timestamp: time.Now(),
			Activity:  "RECONCILING",
			Symbol:    grid.symbol,
			Message:   fmt.Sprintf("Grid %s %s open for %s; cancel failed, will retry: %v", order.side, order.clientOrderID, now.Sub(order.submittedAt).Round(time.Second), err),
			Level:     "warning",
		})
		return
	}
	logger.Info("Grid stale order cancel requested", "symbol", grid.symbol, "clientOrderId", order.clientOrderID)
	s.broadcaster.BroadcastBotActivity(&model.BotActivity{
		Timestamp: time.Now(),
		Activity:  "ORDER_CANCELING",
		Symbol:    grid.symbol,
		Message:   fmt.Sprintf("Grid %s %s open for %s; cancel requested", order.side, order.clientOrderID, now.Sub(order.submittedAt).Round(time.Second)),
		Level:     "info",
	})
}

// applyGridReport applies one order report to the book and clears or keeps
// the pending order.
func (s *BotServiceImpl) applyGridReport(grid gridParams, book *gridBook, order *gridPendingOrder, report gridOrderReport) string {
	order.note(report)
	switch report.state {
	case gridOrderFilled:
		book.pending = nil
		qty := report.executedQty
		if qty <= 0 {
			qty = order.quantity
		}
		s.recordGridFill(grid, book, order, qty)
		return order.side

	case gridOrderDone:
		book.pending = nil
		if report.executedQty > 0 {
			s.recordGridFill(grid, book, order, report.executedQty)
			return order.side
		}
		s.broadcaster.BroadcastBotActivity(&model.BotActivity{
			Timestamp: time.Now(),
			Activity:  "ORDER_FAILED",
			Symbol:    grid.symbol,
			Message:   fmt.Sprintf("Grid %s %s ended without a fill", order.side, order.clientOrderID),
			Level:     "warning",
		})
		return ""

	case gridOrderNotFound:
		if !order.gone(book.now()) {
			// The request may still be in flight; keep waiting.
			return ""
		}
		book.pending = nil
		if order.executedQty > 0 { // reported before it went missing
			s.recordGridFill(grid, book, order, order.executedQty)
			return order.side
		}
		message, level := order.giveUp()
		if order.lost {
			book.lost = append(book.lost, order)
		}
		logger.Warn("Grid order not found on the exchange", "symbol", grid.symbol, "clientOrderId", order.clientOrderID, "mayHaveFilled", order.lost)
		s.broadcaster.BroadcastBotActivity(&model.BotActivity{
			Timestamp: time.Now(),
			Activity:  "ORDER_FAILED",
			Symbol:    grid.symbol,
			Message:   fmt.Sprintf("Grid %s %s %s; the level can be retried", order.side, order.clientOrderID, message),
			Level:     level,
		})
		return ""

	default: // gridOrderOpen
		order.unknown, order.missingSince = false, time.Time{}
		book.pending = order
		s.broadcaster.BroadcastBotActivity(&model.BotActivity{
			Timestamp: time.Now(),
			Activity:  "ORDER_OPEN",
			Symbol:    grid.symbol,
			Message:   fmt.Sprintf("Grid %s %s is open on the exchange (executed %.8f); waiting for it to fill", order.side, order.clientOrderID, report.executedQty),
			Level:     "info",
		})
		return ""
	}
}

// recordGridFill applies a confirmed fill to the book and the bot status.
func (s *BotServiceImpl) recordGridFill(grid gridParams, book *gridBook, order *gridPendingOrder, qty float64) {
	if order.exit {
		book.recordExit(order, qty)
	} else {
		book.record(order.side, order.level, qty)
		if order.side == "BUY" {
			book.addCost(qty, order.fillPrice(), order.provider)
			book.fees += order.baseFee
			book.proof, book.boughtAt = proofOf(order), book.now()
		}
	}
	price := order.fillPrice()
	logger.Info("Grid "+order.side+" executed", "symbol", grid.symbol, "price", price, "qty", qty, "position", book.position)

	s.broadcaster.BroadcastTradeNotification(&model.TradeNotification{
		ID:        fmt.Sprintf("trade_%d", time.Now().UnixMilli()),
		Symbol:    model.TradeSymbol(grid.symbol),
		Side:      model.OrderSide(order.side),
		Quantity:  qty,
		Price:     price,
		Total:     qty * price,
		Type:      "GRID_" + order.side,
		Timestamp: time.Now(),
		Message:   fmt.Sprintf("Grid %s %.4f @ %.2f (position %.8f)", order.side, qty, price, book.position),
	})

	s.runningMu.Lock()
	s.tradesCount++
	s.botStatus.TotalTrades = s.tradesCount
	s.botStatus.TotalProfit = s.totalProfit
	s.runningMu.Unlock()
}

// liveGridExchange adapts the configured exchange to gridExchange. record
// durably notes the (symbol, exchange) an order is about to go to; the kill
// switch drains by it, so no order is placed without it.
type liveGridExchange struct {
	symbol  string
	manager *exchange.ExchangeManager
	client  *bitkub.Client
	record  func(exchange string) error
}

// providerPlacer is the part of the exchange manager placement needs.
type providerPlacer interface {
	GetCurrentProvider() config.ExchangeProvider
	PlaceOrderWithClientIDOn(ctx context.Context, provider config.ExchangeProvider, symbol, side string, quantity, price float64, clientOrderID string) (*exchange.OrderReport, error)
	PlaceOrderOn(ctx context.Context, provider config.ExchangeProvider, symbol, side string, quantity, price float64) (interface{}, error)
}

// providerOrders is the part of the exchange manager lookups and cancels need.
type providerOrders interface {
	GetCurrentProvider() config.ExchangeProvider
	LookupOrderByClientIDOn(ctx context.Context, provider config.ExchangeProvider, symbol, clientOrderID string, since time.Time) (*exchange.OrderReport, error)
	CancelOrderByClientIDOn(ctx context.Context, provider config.ExchangeProvider, symbol, clientOrderID string, since time.Time) error
}

// orderProvider is the provider an order went to, or the current one for an
// order placed before providers were recorded.
func orderProvider(p providerOrders, provider string) config.ExchangeProvider {
	if provider == "" {
		return p.GetCurrentProvider()
	}
	return config.ExchangeProvider(provider)
}

func lookupOnProvider(ctx context.Context, p providerOrders, provider, symbol, clientOrderID string, submittedAt time.Time) (gridOrderReport, error) {
	report, err := p.LookupOrderByClientIDOn(ctx, orderProvider(p, provider), symbol, clientOrderID, submittedAt)
	if errors.Is(err, exchange.ErrOrderNotFound) {
		return gridOrderReport{state: gridOrderNotFound}, nil
	}
	if err != nil {
		return gridOrderReport{}, err
	}
	return gridOrderReport{state: gridStateFromStatus(report.Status), executedQty: report.ExecutedQty, avgPrice: report.AvgPrice, baseFee: report.BaseFee}, nil
}

func cancelOnProvider(ctx context.Context, p providerOrders, provider, symbol, clientOrderID string, submittedAt time.Time) error {
	err := p.CancelOrderByClientIDOn(ctx, orderProvider(p, provider), symbol, clientOrderID, submittedAt)
	if errors.Is(err, exchange.ErrOrderNotFound) {
		// Not open any more: the next lookup reports the final state.
		return nil
	}
	return err
}

func recordExchange(record func(string) error, ex string) error {
	if record == nil {
		return nil
	}
	if err := record(ex); err != nil {
		// %v, not %w: a timeout here must not read as an unknown exchange outcome.
		return fmt.Errorf("traded symbol not recorded, order not placed: %v", err)
	}
	return nil
}

// placeOnPinnedProvider records the provider and submits to it: the one
// the caller pinned (and recorded with its submission), or, when none is
// given, the current one read once. A provider switch in between cannot send
// the order to an exchange the kill switch does not know about.
func placeOnPinnedProvider(ctx context.Context, p providerPlacer, record func(string) error, pinnedProvider, symbol, clientOrderID, side string, quantity, price float64) (gridOrderReport, error) {
	provider := config.ExchangeProvider(pinnedProvider)
	if provider == "" {
		provider = p.GetCurrentProvider()
	}
	if err := recordExchange(record, string(provider)); err != nil {
		return gridOrderReport{}, err
	}
	pinned := gridOrderReport{provider: string(provider)}
	report, err := p.PlaceOrderWithClientIDOn(ctx, provider, symbol, side, quantity, price, clientOrderID)
	if err == nil {
		return gridOrderReport{state: gridStateFromStatus(report.Status), executedQty: report.ExecutedQty, avgPrice: report.AvgPrice, baseFee: report.BaseFee, provider: pinned.provider}, nil
	}
	if !errors.Is(err, exchange.ErrReconcileUnsupported) {
		return pinned, err
	}
	// No client order IDs on this exchange: a success is taken as a fill
	// (previous behavior) and an unknown outcome pauses the grid.
	if _, err := p.PlaceOrderOn(ctx, provider, symbol, side, quantity, price); err != nil {
		return pinned, err
	}
	return gridOrderReport{state: gridOrderFilled, executedQty: quantity, baseFee: assumedFee(side, quantity), provider: pinned.provider}, nil
}

func (e *liveGridExchange) currentProvider() string {
	if e.manager != nil {
		return string(e.manager.GetCurrentProvider())
	}
	return string(config.ExchangeBitkub)
}

func (e *liveGridExchange) place(ctx context.Context, provider, clientOrderID, side string, quantity, price float64) (gridOrderReport, error) {
	if e.manager != nil {
		return placeOnPinnedProvider(ctx, e.manager, e.record, provider, e.symbol, clientOrderID, side, quantity, price)
	}
	if err := recordExchange(e.record, string(config.ExchangeBitkub)); err != nil {
		return gridOrderReport{}, err
	}
	if _, err := e.client.PlaceOrder(e.symbol, side, "MARKET", quantity, price); err != nil {
		return gridOrderReport{}, err
	}
	return gridOrderReport{state: gridOrderFilled, executedQty: quantity, baseFee: assumedFee(side, quantity)}, nil
}

// assumedFee is the fee of an order the exchange reports nothing about.
func assumedFee(side string, quantity float64) float64 {
	if side != "BUY" {
		return 0
	}
	return quantity * exchange.AssumedFeeRate
}

func (e *liveGridExchange) lookup(ctx context.Context, provider, clientOrderID string, submittedAt time.Time) (gridOrderReport, error) {
	if e.manager == nil {
		return gridOrderReport{}, exchange.ErrReconcileUnsupported
	}
	return lookupOnProvider(ctx, e.manager, provider, e.symbol, clientOrderID, submittedAt)
}

func (e *liveGridExchange) cancel(ctx context.Context, provider, clientOrderID string, submittedAt time.Time) error {
	if e.manager == nil {
		return exchange.ErrReconcileUnsupported
	}
	return cancelOnProvider(ctx, e.manager, provider, e.symbol, clientOrderID, submittedAt)
}
