package service

import (
	"context"
	"errors"
	"fmt"
	"math"
	"slices"
	"strings"
	"time"

	"trading-bot-system/backend/internal/adapter/exchange"
	"trading-bot-system/backend/internal/adapter/exchange/bitkub"
	"trading-bot-system/backend/internal/config"
	"trading-bot-system/backend/internal/domain/model"
	"trading-bot-system/backend/internal/domain/repository"
	"trading-bot-system/backend/internal/logger"
	"trading-bot-system/backend/internal/port/input"
)

// Stop-loss, take-profit and trailing-stop exits.
//
// The rule is the one the user who started the bot saved for the symbol (the
// Stop-Loss & Take-Profit card). It covers what this run bought, in grid and
// auto mode, also after a restart (see position_store.go).
//
//   - Once a rule triggers, the exit is latched: it is carried through even if
//     the price comes back while an order is in flight.
//   - An exit is a MARKET order. A limit at the last price would be left
//     behind by a falling market.
//   - An open entry order is cancelled first; nothing is sold while the
//     outcome of another order is unknown.
//   - After a stop, the grid places nothing until the bot is started again:
//     its buy band is exactly where a falling price ends up. After a
//     take-profit it goes on.
//   - Bitkub has none of this: it cannot say for sure what became of an order
//     whose answer was lost, so a market exit could be sold twice. The grid has
//     no exit there; auto keeps the limit order at its start settings.

// exitRetryDelay is the wait after an exit order that was refused.
const exitRetryDelay = 10 * time.Second

// autoLookupTimeout bounds one lookup of an open auto order, latchedPriceTimeout
// the price request of an exit that already triggered: it needs no price, and
// must not wait for one.
const (
	autoLookupTimeout   = 5 * time.Second
	latchedPriceTimeout = 2 * time.Second
)

// exitRuleTimeout bounds one read of the rule, so that a slow database does
// not hold up the price check.
const exitRuleTimeout = 3 * time.Second

// noExitRules reports whether positions on provider are left out of the rules.
func noExitRules(provider string) bool { return provider == string(config.ExchangeBitkub) }

// SetExitRules sets where the bot loops read stop-loss/take-profit rules.
func (s *BotServiceImpl) SetExitRules(rules repository.StopLossTakeProfitRepository) {
	s.runningMu.Lock()
	defer s.runningMu.Unlock()
	s.exitRules = rules
}

// loadExitRule reads the rule of the user who started this run or, when they
// saved none, the one that protected the coins before a restart. No rule is the
// zero value, which never triggers.
func (s *BotServiceImpl) loadExitRule(ctx context.Context, symbol string) (model.StopLossTakeProfit, error) {
	s.runningMu.RLock()
	rules, owners := s.exitRules, []string{s.runOwner, s.heldOwners[symbol]}
	s.runningMu.RUnlock()
	if rules == nil {
		return model.StopLossTakeProfit{}, nil
	}
	ctx, cancel := context.WithTimeout(ctx, exitRuleTimeout)
	defer cancel()
	for _, owner := range slices.Compact(owners) {
		if owner == "" {
			continue
		}
		if rule, err := rules.Get(ctx, owner, symbol); err != nil {
			return model.StopLossTakeProfit{}, err
		} else if rule != nil {
			return *rule, nil
		}
	}
	return model.StopLossTakeProfit{}, nil
}

// exitSizer is implemented by exchanges that know how much can be sold now.
type exitSizer interface {
	// market tells a market from a limit order; smallest is the least the
	// exchange sells (0 = not known); owned is all of the coin on the account,
	// locked or not (-1 = not known).
	sellable(ctx context.Context, provider string, quantity float64, market bool) (qty, smallest, owned float64, err error)
}

// keyedExchange is implemented by exchanges that know their keys.
type keyedExchange interface {
	account(provider string) string
}

func (e *liveGridExchange) account(provider string) string {
	if e.manager == nil {
		return ""
	}
	return e.manager.AccountTag(provider)
}

// accountOf is the tag of the keys ex uses on provider, "" when not known.
func accountOf(ex gridExchange, provider string) string {
	if keyed, ok := ex.(keyedExchange); ok {
		return keyed.account(provider)
	}
	return ""
}

func (e *liveGridExchange) sellable(ctx context.Context, provider string, quantity float64, market bool) (float64, float64, float64, error) {
	if e.manager == nil {
		return quantity, 0, -1, nil
	}
	return e.manager.SellableQuantity(ctx, config.ExchangeProvider(provider), e.symbol, quantity, market)
}

// exitSize returns the quantity to sell of a position of which fees never
// reached the account, and the size below which a rest cannot be sold. When
// the exchange cannot tell, a guess is tried: a refused order is retried, an
// exit that was never sent protects nothing. missing is how much of the
// position is not on the account any more: sold or moved by someone else.
func exitSize(ctx context.Context, ex gridExchange, provider, symbol string, position, fees float64, market bool) (quantity, dust, missing float64) {
	position -= fees
	quantity, dust = position, position*1e-9 // float noise
	sizer, ok := ex.(exitSizer)
	if !ok {
		return quantity, dust, 0
	}
	qty, smallest, owned, err := sizer.sellable(ctx, provider, position, market)
	if err != nil {
		logger.Warn("Exit size not known, trying a guess", "symbol", symbol, "size", qty, "error", err)
		if qty > 0 {
			return qty, dust, 0
		}
		if owned >= 0 {
			return 0, dust, 0 // all of it is locked now: a sale could only take other coins
		}
		return math.Floor(quantity*1e8+1e-4) / 1e8, dust, 0 // no more decimals than any coin has
	}
	if owned >= 0 {
		missing = math.Max(0, position-owned)
	}
	return qty, math.Max(dust, smallest), missing
}

// worthMissing reports whether missing is at least the smallest sellable size:
// less can be a fee.
func worthMissing(missing, dust float64) bool {
	return missing > positionEpsilon && missing >= dust*(1-1e-6)
}

// balanceLag is how long after a buy the balance may not show it yet.
const balanceLag = time.Minute

// reportMissing says that part of a position left the account without the bot.
// It is taken out of the position: a latched exit would otherwise wait for coins
// to arrive and sell those.
func (s *BotServiceImpl) reportMissing(symbol string, missing float64) {
	logger.Warn("Position is not on the account any more", "symbol", symbol, "missing", missing)
	s.broadcaster.BroadcastBotActivity(&model.BotActivity{
		Timestamp: time.Now(),
		Activity:  "CLOSED",
		Symbol:    symbol,
		Message:   fmt.Sprintf("%.8f of the position is not on the exchange account any more (sold or moved outside the bot); the bot stops tracking it", missing),
		Level:     "warning",
	})
}

// buyProof is a buy that filled for a position: it tells whether keys saved
// later are of the account that holds the coins. account is the tag of the keys
// this was last confirmed with.
type buyProof struct {
	clientOrderID string
	submittedAt   time.Time
	account       string
	// ref tells the account itself, "" when not known: other keys with the same
	// one are of the same account, also when they do not find the buy.
	ref string
}

// refExchange is implemented by exchanges that can tell which account their keys are of.
type refExchange interface {
	accountRef(ctx context.Context, provider string) string
}

func (e *liveGridExchange) accountRef(ctx context.Context, provider string) string {
	if e.manager == nil {
		return ""
	}
	return e.manager.AccountRef(ctx, config.ExchangeProvider(provider))
}

func refOf(ctx context.Context, ex gridExchange, provider string) string {
	if known, ok := ex.(refExchange); ok {
		return known.accountRef(ctx, provider)
	}
	return ""
}

func proofOf(order *gridPendingOrder) buyProof {
	return buyProof{clientOrderID: order.clientOrderID, submittedAt: order.submittedAt, account: exchange.OrderAccount(order.clientOrderID)}
}

// confirmAccount reports whether the keys ex uses are of the account that holds
// the coins proof stands for. Other keys than before must find that buy, or have
// the same account reference: those
// of another account would sell its coins, and those of the test network would
// judge by its prices. Bitkub may not find an older buy: then the coins wait for
// the keys they were bought with.
func (s *BotServiceImpl) confirmAccount(ctx context.Context, symbol, provider string, proof *buyProof, ex gridExchange) bool {
	if sameKeys(ex, provider, *proof) {
		if proof.ref == "" && proof.account != "" {
			proof.ref = refOf(ctx, ex, provider) // while the keys still work
		}
		return true
	}
	lookupCtx, cancel := context.WithTimeout(ctx, autoLookupTimeout)
	defer cancel()
	report, err := ex.lookup(lookupCtx, provider, proof.clientOrderID, proof.submittedAt)
	if err == nil && report.state != gridOrderNotFound {
		proof.account = accountOf(ex, provider)
		return true
	}
	if proof.ref != "" && proof.ref == refOf(ctx, ex, provider) {
		proof.account = accountOf(ex, provider)
		return true
	}
	logger.Error("Position not watched: exchange keys not confirmed", "symbol", symbol, "error", err)
	s.broadcaster.BroadcastBotActivity(&model.BotActivity{
		Timestamp: time.Now(),
		Activity:  "WAITING",
		Symbol:    symbol,
		Message:   "The exchange keys changed and the position's buy cannot be found with them. Save keys of the account that holds the coins; until then nothing protects them",
		Level:     "error",
	})
	return false
}

// useAccount adds the tag of the keys an order is to be sent with to its client
// order ID; the exchange manager sends and judges it with no others. proof is
// set when coins are held. It reports whether the order may be sent.
func (s *BotServiceImpl) useAccount(ctx context.Context, symbol string, order *gridPendingOrder, proof *buyProof, ex gridExchange) bool {
	if proof != nil && !s.confirmAccount(ctx, symbol, order.provider, proof, ex) {
		return false
	}
	if account := accountOf(ex, order.provider); account != "" {
		order.clientOrderID += "-" + account
	}
	return true
}

// lookupOrder is ex.lookup for an order of a position. A miss counts as one with
// other keys too once those are proven to be of the same account (proof, nil
// without a position). A miss means that the order history lacks the order too
// (see exchange.findInHistory). The account balance is not asked: the owner and
// the strategy trade the same coins there, so it says nothing of one order.
func (s *BotServiceImpl) lookupOrder(ctx context.Context, ex gridExchange, symbol string, order *gridPendingOrder, proof *buyProof) (gridOrderReport, error) {
	report, err := ex.lookup(ctx, order.provider, order.clientOrderID, order.submittedAt)
	if errors.Is(err, exchange.ErrOtherKeys) && proof != nil && proof.account != "" && sameKeys(ex, order.provider, *proof) {
		report, err = sameAccountMiss(err)
	}
	if err == nil && report.state == gridOrderNotFound && order.seen() && !noExitRules(order.provider) {
		return report, errNotFoundNow
	}
	if err == nil && report.executedQty < order.executedQty &&
		(report.state == gridOrderDone || report.state == gridOrderFilled && report.executedQty > 0) {
		// The last answer can leave out a fill that an earlier one had.
		report.executedQty, report.avgPrice, report.baseFee = order.executedQty, 0, order.baseFee
		if order.side == "BUY" {
			report.baseFee = math.Max(order.baseFee, order.executedQty*exchange.AssumedFeeRate)
		}
	}
	if unsureOrder(order, report, err) {
		return s.askAboutOrder(symbol, order, accountOf(ex, order.provider))
	}
	if err == nil || errors.Is(err, exchange.ErrOtherKeys) {
		s.orderSettled(order.clientOrderID)
	}
	return report, err
}

// sameAccountMiss is what an ErrOtherKeys means once the keys are proven to be
// of the order's account.
func sameAccountMiss(err error) (gridOrderReport, error) {
	if errors.Is(err, exchange.ErrMayBeRenamed) {
		return gridOrderReport{}, exchange.ErrMayBeRenamed
	}
	return gridOrderReport{state: gridOrderNotFound}, nil
}

// unsureOrder reports whether the answer to a lookup leaves open if an order that
// got no answer went through: a sale the exchange does not show, or any order
// while a cancelled one looks like it.
func unsureOrder(order *gridPendingOrder, report gridOrderReport, err error) bool {
	return !order.seen() && !errors.Is(err, exchange.ErrOtherKeys) &&
		(errors.Is(err, exchange.ErrMayBeRenamed) || err == nil && report.state == gridOrderNotFound && order.sellsOnce())
}

// askedOrder is a question to the user, orderAnswer what they said. account is
// the tag of the keys it was asked with: with others the user would look at
// another account.
type askedOrder struct {
	model.UnsureOrder
	account string
}

type orderAnswer struct {
	filled  bool
	part    float64 // how much of it filled, 0 = all
	account string
}

// askAboutOrder answers for an order the exchange does not show: with the user's
// word once there is one, else it puts the question into the status.
func (s *BotServiceImpl) askAboutOrder(symbol string, order *gridPendingOrder, account string) (gridOrderReport, error) {
	s.askMu.Lock()
	defer s.askMu.Unlock()
	answer, ok := s.answers[order.clientOrderID]
	delete(s.answers, order.clientOrderID)
	if ok && answer.account == account {
		logger.Warn("Order settled by the user's word", "symbol", symbol, "clientOrderId", order.clientOrderID, "filled", answer.filled)
		if !answer.filled {
			return gridOrderReport{state: gridOrderDone}, nil
		}
		report := gridOrderReport{state: gridOrderFilled, executedQty: order.quantity}
		if answer.part > 0 && answer.part < order.quantity {
			report = gridOrderReport{state: gridOrderDone, executedQty: answer.part}
		}
		if order.side == "BUY" {
			report.baseFee = report.executedQty * exchange.AssumedFeeRate
		}
		return report, nil
	}
	if s.asked == nil {
		s.asked = map[string]askedOrder{}
	}
	s.asked[order.clientOrderID] = askedOrder{model.UnsureOrder{Symbol: symbol, Side: order.side, ClientOrderID: order.clientOrderID,
		Exchange: order.provider, Quantity: order.quantity, SubmittedAt: order.submittedAt}, account}
	return gridOrderReport{state: gridOrderNotFound}, errOrderUnsure
}

func (s *BotServiceImpl) orderSettled(clientOrderID string) {
	s.askMu.Lock()
	defer s.askMu.Unlock()
	delete(s.asked, clientOrderID)
	delete(s.answers, clientOrderID)
}

// answerable reports whether the user can tell about the order now. One sent
// just now may still arrive.
func (s *BotServiceImpl) answerable(o askedOrder) bool {
	return time.Since(o.SubmittedAt) >= gridUnknownGrace &&
		(s.exchangeManager == nil || s.exchangeManager.AccountTag(o.Exchange) == o.account)
}

// AnswerOrder implements input.BotHandler. The loop applies the answer when its
// next lookup still does not find the order.
func (s *BotServiceImpl) AnswerOrder(clientOrderID string, filled bool, part float64) error {
	s.askMu.Lock()
	defer s.askMu.Unlock()
	o, ok := s.asked[clientOrderID]
	if !ok || !s.answerable(o) {
		return input.ErrOrderNotAsked
	}
	if part != 0 && !(filled && part > 0 && part <= o.Quantity) { // NaN too
		return input.ErrOrderPart
	}
	if s.answers == nil {
		s.answers = map[string]orderAnswer{}
	}
	s.answers[clientOrderID] = orderAnswer{filled, part, o.account}
	delete(s.asked, clientOrderID)
	return nil
}

// ordersToAnswer lists what AnswerOrder takes now.
func (s *BotServiceImpl) ordersToAnswer() []model.UnsureOrder {
	s.askMu.Lock()
	defer s.askMu.Unlock()
	var orders []model.UnsureOrder
	for _, o := range s.asked {
		if s.answerable(o) {
			orders = append(orders, o.UnsureOrder)
		}
	}
	slices.SortFunc(orders, func(a, b model.UnsureOrder) int { return strings.Compare(a.ClientOrderID, b.ClientOrderID) })
	return orders
}

// sellsOnce reports whether a miss never clears the order. After a sale that got
// no answer the bot would sell the same coins again, by its stop or by the grid.
// Bitkub forgets old orders; no rule sells there.
func (o *gridPendingOrder) sellsOnce() bool {
	return o.exit || o.side == "SELL" && !noExitRules(o.provider)
}

// errOrderUnsure: an order got no answer. The exchange can be late to show it, and
// a sale sent again could take other coins of the account, so only the user can
// say that it did not happen.
var errOrderUnsure = errors.New("the order got no answer and the exchange does not show it; it is not sent again. " +
	"Until you say on the dashboard whether it went through, nothing protects the coins of this symbol")

// errNotFoundNow: how much of the order filled is not known, and a guess could
// sell coins of the owner. It is asked again, and stays open until then.
var errNotFoundNow = errors.New("the exchange had this order and does not find it now")

// exitClosed reports whether the rest of a position is too small to sell. A
// rest of exactly dust can be sold, so float noise must not write it off.
func exitClosed(rest, dust float64) bool {
	return rest <= positionEpsilon || rest < dust*(1-1e-6)
}

// reportExit tells the user, once per exit, why a position is being closed.
func (s *BotServiceImpl) reportExit(symbol, reason string, entry, price float64) {
	level := "error"
	if reason == model.ExitTakeProfit {
		level = "success"
	}
	logger.Warn("Exit rule triggered", "symbol", symbol, "reason", reason, "entry", entry, "price", price)
	s.broadcaster.BroadcastBotActivity(&model.BotActivity{
		Timestamp: time.Now(),
		Activity:  reason,
		Symbol:    symbol,
		Message:   fmt.Sprintf("%s triggered at %.2f (bought at %.2f on average, %+.2f%%); selling the position", reason, price, entry, (price-entry)/entry*100),
		Level:     level,
	})
}

func (s *BotServiceImpl) reportNothingSellable(symbol, reason string, position float64) {
	logger.Error("Exit not possible: nothing sellable", "symbol", symbol, "reason", reason, "position", position)
	s.broadcaster.BroadcastBotActivity(&model.BotActivity{
		Timestamp: time.Now(),
		Activity:  "ORDER_FAILED",
		Symbol:    symbol,
		Message:   fmt.Sprintf("%s: the exchange can sell nothing of the position of %.8f at market now (locked, or too small for a market order); it stays watched and is tried again unless it is too small for any order. You can sell it by hand", reason, position),
		Level:     "error",
	})
}

// --- grid -------------------------------------------------------------------

// refreshExitRule reads the rule for this tick. After a failed read the last
// one stays in force; before the first good read the grid does not buy.
func (s *BotServiceImpl) refreshExitRule(ctx context.Context, symbol string, book *gridBook) {
	rule, err := s.loadExitRule(ctx, symbol)
	if err == nil {
		book.rule, book.ruleRead, book.ruleMissing = rule, true, false
		return
	}
	logger.Warn("Stop-loss rule not read", "symbol", symbol, "error", err)
	book.ruleMissing = !book.ruleRead
}

// watchExit updates the highest price and latches an exit when a rule triggers.
func (s *BotServiceImpl) watchExit(symbol string, book *gridBook, price float64) {
	quantity, cost := book.held()
	if quantity <= positionEpsilon || price <= 0 {
		return
	}
	entry := cost / quantity
	// The price was at least the entry when it was bought.
	book.peak = math.Max(math.Max(book.peak, entry), price)
	if book.exiting != "" {
		return
	}
	if reason := book.exitReason(entry, book.peak, price); reason != "" {
		book.exiting = reason
		s.reportExit(symbol, reason, entry, price)
	}
}

// exitReason is the rule that says to sell what the book holds, "" for none.
func (b *gridBook) exitReason(entry, peak, price float64) string {
	if noExitRules(b.holdingProvider()) {
		return ""
	}
	return b.rule.ExitReason(entry, peak, price)
}

// held is what was bought so far and its cost, including the filled part of a
// buy that is still open.
func (b *gridBook) held() (quantity, cost float64) {
	quantity, cost = b.position, b.cost
	if p := b.pending; p != nil && p.side == "BUY" && p.executedQty > 0 {
		quantity += p.executedQty
		cost += p.executedQty * p.fillPrice()
	}
	return quantity, cost
}

// heldProof is the buy that proves the account of what the book holds, nil when
// it holds nothing.
func (b *gridBook) heldProof() *buyProof {
	if b.position > positionEpsilon {
		return &b.proof
	}
	if p := b.pending; p != nil && p.side == "BUY" && p.executedQty > 0 {
		proof := proofOf(p)
		return &proof
	}
	return nil
}

// holdingProvider is the exchange whose price matters for the exit rule: the
// one the coins are on, or "" for the selected one.
func (b *gridBook) holdingProvider() string {
	if b.position > positionEpsilon {
		return b.provider
	}
	if p := b.pending; p != nil && p.side == "BUY" {
		return p.provider
	}
	return ""
}

// fetchPriceOn is fetchPrice on the named exchange ("" = the selected one).
func fetchPriceOn(ctx context.Context, manager *exchange.ExchangeManager, client *bitkub.Client, provider, symbol string) (float64, error) {
	if manager == nil || provider == "" {
		return fetchPrice(ctx, manager, client, symbol)
	}
	ticker, err := manager.GetTickerOn(ctx, config.ExchangeProvider(provider), symbol)
	if err != nil {
		return 0, err
	}
	if ticker == nil || ticker.LastPrice <= 0 {
		return 0, fmt.Errorf("no valid price for %s on %s", symbol, provider)
	}
	return ticker.LastPrice, nil
}

// fetchPriceFor is fetchPriceOn that hardly waits when an exit is latched.
func fetchPriceFor(ctx context.Context, latched bool, manager *exchange.ExchangeManager, client *bitkub.Client, provider, symbol string) (float64, error) {
	if latched {
		var cancel context.CancelFunc
		ctx, cancel = context.WithTimeout(ctx, latchedPriceTimeout)
		defer cancel()
	}
	return fetchPriceOn(ctx, manager, client, provider, symbol)
}

// positionProvider is the exchange an auto position was bought on.
func (s *BotServiceImpl) positionProvider(symbol string) string {
	s.runningMu.RLock()
	defer s.runningMu.RUnlock()
	if pos := s.positions[symbol]; s.botMode == model.BotModeAuto && pos != nil {
		return pos.provider
	}
	return ""
}

// reconcileAutoOrders looks up every open auto order, so that a fill is
// protected without waiting for another signal. A rule that triggers on a
// partly filled buy cancels the rest; the exit follows once the order is final.
func (s *BotServiceImpl) reconcileAutoOrders(ctx context.Context, orders *signalOrderBook, cfg input.SignalConfig, manager *exchange.ExchangeManager, client *bitkub.Client) {
	for symbol := range orders.lost {
		s.followLostAuto(ctx, orders, symbol, s.liveExchange(ctx, symbol, manager, client))
	}
	for symbol, order := range orders.pending {
		if ctx.Err() != nil {
			return
		}
		ex := s.liveExchange(ctx, symbol, manager, client)
		_, final := s.reconcileSignalOrder(ctx, orders, symbol, order, ex)
		if final || noExitRules(order.provider) {
			continue
		}
		if order.side != "BUY" || order.executedQty <= 0 {
			continue
		}
		proof := proofOf(order)
		if !s.confirmAccount(ctx, symbol, order.provider, &proof, ex) {
			continue // its price may be of another network
		}
		if order.stopReason == "" {
			price, err := fetchPriceOn(ctx, manager, client, order.provider, symbol)
			if err != nil {
				logger.Warn("Stop-loss check without a price", "symbol", symbol, "error", err)
				continue
			}
			s.watchAutoPartialFill(symbol, order, s.autoExitRule(ctx, orders, symbol, cfg.StopLossPct, cfg.TakeProfitPct), price)
		}
		if order.stopReason != "" {
			order.cancelNow = true
			s.cancelStaleSignalOrder(ctx, orders, symbol, order, ex)
		}
	}
}

// watchAutoPartialFill latches an exit on the filled part of an open buy.
func (s *BotServiceImpl) watchAutoPartialFill(symbol string, order *gridPendingOrder, rule model.StopLossTakeProfit, price float64) {
	// Together with what is held already: the exit sells all of it.
	quantity, entry, peak := order.executedQty, order.fillPrice(), order.peak
	s.runningMu.RLock()
	if pos := s.positions[symbol]; pos != nil && pos.quantity > positionEpsilon {
		entry = (entry*quantity + pos.entryPrice*pos.quantity) / (quantity + pos.quantity)
		peak = math.Max(peak, pos.peakPrice)
	}
	s.runningMu.RUnlock()
	order.peak = math.Max(math.Max(peak, entry), price)
	if reason := rule.ExitReason(entry, order.peak, price); reason != "" {
		order.stopReason = reason
		s.reportExit(symbol, reason, entry, price)
	}
}

// gridExitStep carries a latched exit on. It reports whether the tick is used
// up, so that the grid places nothing else.
func (s *BotServiceImpl) gridExitStep(ctx context.Context, grid gridParams, book *gridBook, price float64, ex gridExchange) (side string, handled bool) {
	if book.exiting != "" && book.position <= positionEpsilon {
		book.stoppedBy = stopLatch(book.exiting)
		book.exiting = ""
		book.exitRetryAt = time.Time{}
	}
	if book.exiting == "" {
		if book.stoppedBy == "" {
			return "", false
		}
		s.broadcaster.BroadcastBotActivity(&model.BotActivity{
			Timestamp: time.Now(),
			Activity:  "WAITING",
			Symbol:    grid.symbol,
			Message:   fmt.Sprintf("Position closed by %s; the grid buys nothing until the bot is stopped and started again", book.stoppedBy),
			Level:     "warning",
		})
		return "", true
	}
	if ctx.Err() != nil || book.now().Before(book.exitRetryAt) {
		return "", true
	}

	// A restart from here on goes on with the exit, also when the price recovers.
	if err := s.saveGrid(grid.symbol, book, nil); err != nil {
		logger.Warn("Triggered exit not stored", "symbol", grid.symbol, "error", err)
	}

	// The coins are on the exchange they were bought on.
	provider := book.provider
	if provider == "" {
		provider = ex.currentProvider()
	}
	quantity, dust, missing := exitSize(ctx, ex, provider, grid.symbol, book.position, book.fees, true)
	book.exitRetryAt = book.now().Add(exitRetryDelay)
	if worthMissing(missing, dust) && sameKeys(ex, provider, book.proof) && book.now().Sub(book.boughtAt) >= balanceLag {
		s.reportMissing(grid.symbol, missing)
		book.reduce(missing)
	}
	if quantity <= 0 {
		s.reportNothingSellable(grid.symbol, book.exiting, book.position)
		if exitClosed(book.position-book.fees, dust) {
			book.reduce(book.position) // too small to ever sell
			book.heldLevels = make(map[int]bool)
		}
		return "", true
	}
	return s.submitGridOrder(ctx, grid, book, &gridPendingOrder{
		clientOrderID: book.nextClientOrderID(),
		side:          "SELL",
		quantity:      quantity,
		price:         price,
		submittedAt:   book.now(),
		provider:      provider,
		exit:          true,
		dust:          dust,
	}, ex), true
}

// recordExit applies an exit fill. Only a rest the exchange would not sell is
// written off; coins that were locked stay in the position.
func (b *gridBook) recordExit(order *gridPendingOrder, quantity float64) {
	b.reduce(quantity)
	if exitClosed(b.position-b.fees, order.dust) {
		b.reduce(b.position)
	}
	if b.position == 0 {
		b.heldLevels = make(map[int]bool)
	} else {
		b.exitRetryAt = time.Time{} // sell the rest on the next tick
	}
}

// reduce takes quantity out of the position at its average cost.
func (b *gridBook) reduce(quantity float64) {
	if quantity+positionEpsilon >= b.position {
		b.position, b.fees, b.cost, b.peak = 0, 0, 0, 0
		return
	}
	b.cost *= (b.position - quantity) / b.position
	b.position -= quantity
}

// --- auto -------------------------------------------------------------------

// exitRuleKnown reports whether the saved rule of symbol was read in this run,
// reading it now if not.
func (s *BotServiceImpl) exitRuleKnown(ctx context.Context, orders *signalOrderBook, symbol string) bool {
	if _, ok := orders.rules[symbol]; ok {
		return true
	}
	saved, err := s.loadExitRule(ctx, symbol)
	if err != nil {
		logger.Warn("Stop-loss rule not read", "symbol", symbol, "error", err)
		return false
	}
	orders.rules[symbol] = saved
	return true
}

// autoExitRule is the exit rule for one auto position: what the user saved in
// the card, or the start parameters while everything there is off. Until the saved
// rule was read once nothing triggers: a sale at another threshold than the
// user's cannot be taken back.
func (s *BotServiceImpl) autoExitRule(ctx context.Context, orders *signalOrderBook, symbol string, stopLoss, takeProfit float64) model.StopLossTakeProfit {
	saved, err := s.loadExitRule(ctx, symbol)
	if err != nil {
		logger.Warn("Stop-loss rule not read, using the last one", "symbol", symbol, "error", err)
		var known bool
		if saved, known = orders.rules[symbol]; !known {
			return model.StopLossTakeProfit{}
		}
	} else {
		orders.rules[symbol] = saved
	}
	if saved.Enabled {
		return saved
	}
	return model.StopLossTakeProfit{StopLossPercent: stopLoss * 100, TakeProfitPercent: takeProfit * 100, Enabled: true}
}

// bitkubAutoExit is the exit of an auto position on Bitkub: a limit order at
// the last price when the start settings say so, judged anew at every check.
func (s *BotServiceImpl) bitkubAutoExit(ctx context.Context, orders *signalOrderBook, symbol string, entry, price float64, cfg input.SignalConfig) {
	rule := model.StopLossTakeProfit{StopLossPercent: cfg.StopLossPct * 100, TakeProfitPercent: cfg.TakeProfitPct * 100, Enabled: true}
	reason := rule.ExitReason(entry, math.Max(entry, price), price)
	if reason == "" {
		return
	}
	s.reportExit(symbol, reason, entry, price)
	s.executeSignalTrade(ctx, orders, symbol, "SELL", cfg)
}

// sameKeys reports whether provider still has the keys proof was confirmed with.
func sameKeys(ex gridExchange, provider string, proof buyProof) bool {
	return proof.account == "" || proof.account == accountOf(ex, provider)
}

// dropMissing takes what left the account out of an auto position and returns
// how much that was.
func (s *BotServiceImpl) dropMissing(ex gridExchange, orders *signalOrderBook, symbol string, missing, dust float64) float64 {
	s.runningMu.RLock()
	pos := s.positions[symbol]
	s.runningMu.RUnlock()
	if pos == nil || !worthMissing(missing, dust) || !sameKeys(ex, pos.provider, pos.proof) || orders.now().Sub(pos.boughtAt) < balanceLag {
		return 0
	}
	s.reportMissing(symbol, missing)
	s.runningMu.Lock()
	pos.quantity -= missing
	s.runningMu.Unlock()
	return missing
}

// autoExitStep checks one auto position against its rule and carries a latched
// exit on.
func (s *BotServiceImpl) autoExitStep(ctx context.Context, orders *signalOrderBook, symbol string, rule model.StopLossTakeProfit, price float64, ex gridExchange) {
	s.runningMu.Lock()
	pos := s.positions[symbol]
	if pos == nil || pos.quantity <= positionEpsilon {
		s.runningMu.Unlock()
		return
	}
	pos.peakPrice = math.Max(math.Max(pos.peakPrice, pos.entryPrice), price)
	triggered := false
	if pos.exiting == "" {
		pos.exiting = rule.ExitReason(pos.entryPrice, pos.peakPrice, price)
		triggered = pos.exiting != ""
	}
	reason, entry := pos.exiting, pos.entryPrice
	s.runningMu.Unlock()

	if reason == "" {
		return
	}
	if triggered {
		s.reportExit(symbol, reason, entry, price)
	}

	if pending := orders.pending[symbol]; pending != nil {
		pending.cancelNow = !pending.exit
		if _, final := s.reconcileSignalOrder(ctx, orders, symbol, pending, ex); !final {
			if pending.cancelNow && pending.exitCancels() {
				s.cancelStaleSignalOrder(ctx, orders, symbol, pending, ex) // also when the lookup failed
			}
			return
		}
	}
	if ctx.Err() != nil || orders.now().Before(orders.exitRetryAt[symbol]) {
		return
	}
	s.runningMu.RLock()
	position, fees, provider := 0.0, 0.0, ""
	if pos := s.positions[symbol]; pos != nil {
		position, fees, provider = pos.quantity, pos.fees, pos.provider
	}
	s.runningMu.RUnlock()
	if position <= positionEpsilon {
		return // the order just looked up already sold it
	}
	// A restart from here on goes on with the exit, also when the price recovers.
	if err := s.saveAuto(symbol, nil); err != nil {
		logger.Warn("Triggered exit not stored", "symbol", symbol, "error", err)
	}
	if provider == "" {
		provider = ex.currentProvider()
	}
	quantity, dust, missing := exitSize(ctx, ex, provider, symbol, position, fees, true)
	orders.exitRetryAt[symbol] = orders.now().Add(exitRetryDelay)
	position -= s.dropMissing(ex, orders, symbol, missing, dust)
	if quantity <= 0 {
		s.reportNothingSellable(symbol, reason, position)
		if exitClosed(position-fees, dust) { // too small to ever sell
			s.runningMu.Lock()
			delete(s.positions, symbol)
			s.runningMu.Unlock()
			delete(orders.exitRetryAt, symbol)
		}
		return
	}
	s.submitSignalOrder(ctx, orders, symbol, &gridPendingOrder{
		clientOrderID: orders.nextClientOrderID(),
		side:          "SELL",
		quantity:      quantity,
		price:         price,
		submittedAt:   orders.now(),
		provider:      provider,
		exit:          true,
		dust:          dust,
	}, ex)
}
