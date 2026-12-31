package service

import (
	"context"
	"errors"
	"math"
	"testing"
	"time"

	"trading-bot-system/backend/internal/domain/model"
)

type placedOrder struct {
	id, provider, side string
	quantity, price    float64
}

// exitExchange fills every order unless told otherwise and sells at most free
// (0 = no limit), in multiples of step.
type exitExchange struct {
	*scriptedExchange
	orders   []placedOrder
	free     float64
	step     float64
	fee      float64 // baseFee reported for a filled buy
	noFree   bool
	keys     string // tag of the keys in use
	gone     bool   // free is all there is on the account
	sizeErr  error
	leaveNew bool
}

func newExitExchange() *exitExchange {
	return &exitExchange{scriptedExchange: newScriptedExchange()}
}

func (e *exitExchange) place(ctx context.Context, provider, id, side string, quantity, price float64) (gridOrderReport, error) {
	e.orders = append(e.orders, placedOrder{id, provider, side, quantity, price})
	if err := e.placeErr; err != nil {
		e.placeErr = nil
		return gridOrderReport{provider: provider}, err
	}
	if e.leaveNew {
		return gridOrderReport{state: gridOrderOpen, provider: provider}, nil
	}
	report := gridOrderReport{state: gridOrderFilled, executedQty: quantity, provider: provider}
	if side == "BUY" {
		report.baseFee = e.fee
	}
	return report, nil
}

func (e *exitExchange) sellable(ctx context.Context, provider string, quantity float64, market bool) (float64, float64, float64, error) {
	owned := -1.0
	if e.gone {
		owned = e.free
	}
	if e.sizeErr != nil {
		if e.gone && e.free == 0 {
			return 0, 0, 1, e.sizeErr // read: all of it is locked
		}
		return 0, 0, -1, e.sizeErr
	}
	if e.noFree {
		return 0, e.step, owned, nil
	}
	if e.free > 0 {
		quantity = math.Min(quantity, e.free)
	}
	return quantity, e.step, owned, nil
}

func (e *exitExchange) account(string) string { return e.keys }

func (e *exitExchange) sells() (out []placedOrder) {
	for _, o := range e.orders {
		if o.side == "SELL" {
			out = append(out, o)
		}
	}
	return out
}

type ruleStore struct {
	rules map[string]model.StopLossTakeProfit
	err   error
}

func (r *ruleStore) Get(ctx context.Context, userID, symbol string) (*model.StopLossTakeProfit, error) {
	if r.err != nil {
		return nil, r.err
	}
	if rule, ok := r.rules[userID+":"+symbol]; ok {
		return &rule, nil
	}
	return nil, nil
}
func (r *ruleStore) Save(ctx context.Context, rule model.StopLossTakeProfit) error { return nil }
func (r *ruleStore) Delete(ctx context.Context, userID, symbol string) error       { return nil }

func exitGrid(rule model.StopLossTakeProfit) (*BotServiceImpl, *recordingBroadcaster, *gridBook, *exitExchange, *time.Time) {
	rb := &recordingBroadcaster{}
	svc := NewBotService(&MockBotStatusRepository{}, &MockRedisPublisher{}, rb)
	book := newGridBook(testGrid)
	now := time.Unix(1_700_000_000, 0)
	book.now = func() time.Time { return now }
	book.rule = rule
	return svc, rb, book, newExitExchange(), &now
}

func stopAt(percent float64) model.StopLossTakeProfit {
	return model.StopLossTakeProfit{StopLossPercent: percent, Enabled: true}
}

func activities(rb *recordingBroadcaster, name string) (n int) {
	for _, a := range rb.activities {
		if a.Activity == name {
			n++
		}
	}
	return n
}

func TestExitReason(t *testing.T) {
	trailing := model.StopLossTakeProfit{TrailingStop: true, TrailingStopPercent: 10, Enabled: true}
	both := model.StopLossTakeProfit{StopLossPercent: 5, TakeProfitPercent: 10, Enabled: true}
	off := both
	off.Enabled = false
	cases := []struct {
		name               string
		rule               model.StopLossTakeProfit
		entry, peak, price float64
		want               string
	}{
		{"above the stop", both, 100, 100, 95.01, ""},
		{"at the stop", both, 100, 100, 95, model.ExitStopLoss},
		{"below the target", both, 100, 109, 109.9, ""},
		{"at the target", both, 100, 111, 111, model.ExitTakeProfit},
		{"trailing holds", trailing, 100, 150, 136, ""},
		{"trailing follows the peak up", trailing, 100, 150, 135, model.ExitTrailingStop},
		{"switched off", off, 100, 100, 1, ""},
		{"no entry price", both, 0, 0, 1, ""},
		{"no price", both, 100, 100, 0, ""},
	}
	for _, c := range cases {
		if got := c.rule.ExitReason(c.entry, c.peak, c.price); got != c.want {
			t.Errorf("%s: got %q, want %q", c.name, got, c.want)
		}
	}
}

func TestGridStopLossSellsAllAtMarketAndStopsBuying(t *testing.T) {
	svc, rb, book, ex, _ := exitGrid(stopAt(10))
	ctx := context.Background()

	svc.gridStep(ctx, testGrid, book, 120, ex) // BUY 1 @ 120
	svc.gridStep(ctx, testGrid, book, 109, ex) // -9.2%: held
	if len(ex.sells()) != 0 {
		t.Fatalf("sold above the stop: %+v", ex.orders)
	}
	svc.gridStep(ctx, testGrid, book, 108, ex) // -10%
	sells := ex.sells()
	if len(sells) != 1 || sells[0].quantity != 1 || sells[0].price != 0 {
		t.Fatalf("want one MARKET sell (price 0) of the whole position, got %+v", sells)
	}
	if book.position != 0 || activities(rb, model.ExitStopLoss) != 1 {
		t.Fatalf("position=%v stop activities=%d", book.position, activities(rb, model.ExitStopLoss))
	}
	// The price is still in the buy band: nothing may be bought back.
	for i := 0; i < 5; i++ {
		svc.gridStep(ctx, testGrid, book, 105, ex)
	}
	if len(ex.orders) != 2 {
		t.Fatalf("the grid traded after its stop-loss: %+v", ex.orders)
	}
}

func TestGridStopLossUsesAveragePriceOfAllLevels(t *testing.T) {
	grid := testGrid
	grid.upperPrice, grid.gridLevels = 400, 2 // buy band <= 250
	svc, _, book, ex, _ := exitGrid(stopAt(10))
	ctx := context.Background()
	book.record("BUY", 0, 1)
	book.addCost(1, 200, "binance_th")
	book.record("BUY", 1, 3)
	book.addCost(3, 100, "binance_th") // average 125, stop at 112.5

	svc.gridStep(ctx, grid, book, 113, ex)
	if len(ex.sells()) != 0 {
		t.Fatalf("sold above the stop of the average price: %+v", ex.orders)
	}
	svc.gridStep(ctx, grid, book, 112, ex)
	if s := ex.sells(); len(s) != 1 || s[0].quantity != 4 || s[0].provider != "binance_th" {
		t.Fatalf("want the whole position sold where it was bought, got %+v", s)
	}
}

func TestGridTakeProfitSellsAllAndGridGoesOn(t *testing.T) {
	svc, _, book, ex, _ := exitGrid(model.StopLossTakeProfit{TakeProfitPercent: 20, Enabled: true})
	ctx := context.Background()
	svc.gridStep(ctx, testGrid, book, 110, ex)
	svc.gridStep(ctx, testGrid, book, 133, ex) // +20.9%, middle of the grid
	if s := ex.sells(); len(s) != 1 || book.position != 0 {
		t.Fatalf("take-profit did not close the position: %+v", ex.orders)
	}
	svc.gridStep(ctx, testGrid, book, 110, ex)
	if len(ex.orders) != 3 || ex.orders[2].side != "BUY" {
		t.Fatalf("the grid must go on after a take-profit: %+v", ex.orders)
	}
}

func TestGridTrailingStopFollowsThePeak(t *testing.T) {
	svc, _, book, ex, _ := exitGrid(model.StopLossTakeProfit{TrailingStop: true, TrailingStopPercent: 10, Enabled: true})
	ctx := context.Background()
	svc.gridStep(ctx, testGrid, book, 120, ex)
	svc.gridStep(ctx, testGrid, book, 160, ex)
	svc.gridStep(ctx, testGrid, book, 145, ex)
	if len(ex.sells()) != 0 {
		t.Fatal("sold less than 10% below the peak")
	}
	svc.gridStep(ctx, testGrid, book, 144, ex)
	if len(ex.sells()) != 1 {
		t.Fatalf("trailing stop did not sell: %+v", ex.orders)
	}
}

func TestGridExitSellsWhatTheFeeLeftAndCloses(t *testing.T) {
	svc, _, book, ex, _ := exitGrid(stopAt(10))
	ctx := context.Background()
	ex.fee = 0.001
	svc.gridStep(ctx, testGrid, book, 120, ex)
	ex.free, ex.step = 5, 0.001 // the account also holds coins of the owner
	svc.gridStep(ctx, testGrid, book, 100, ex)
	if s := ex.sells(); len(s) != 1 || math.Abs(s[0].quantity-0.999) > 1e-12 || book.position != 0 || book.fees != 0 {
		t.Fatalf("sells=%+v position=%v fees=%v", s, book.position, book.fees)
	}
}

// Two units held, one locked elsewhere, lot step one: the locked unit can be
// sold later, so it is not dust.
func TestExitKeepsALockedLot(t *testing.T) {
	ctx := context.Background()
	svc, _, book, ex, _ := exitGrid(stopAt(10))
	book.record("BUY", 0, 2)
	book.addCost(2, 120, "")
	ex.free, ex.step = 1, 1
	svc.gridStep(ctx, testGrid, book, 100, ex)
	if book.position != 1 || book.exiting == "" {
		t.Fatalf("grid: position=%v exiting=%q", book.position, book.exiting)
	}
	svc.gridStep(ctx, testGrid, book, 100, ex)
	if len(ex.sells()) != 2 || book.position != 0 {
		t.Fatalf("grid: sells=%+v position=%v", ex.sells(), book.position)
	}

	auto, _ := newSignalTestService(model.BotModeAuto)
	auto.positions["BTCUSDT"] = &positionInfo{entryPrice: 120, quantity: 2}
	orders := newSignalOrderBook()
	signalClock(orders)
	ex = newExitExchange()
	ex.free, ex.step = 1, 1
	auto.autoExitStep(ctx, orders, "BTCUSDT", stopAt(10), 100, ex)
	if pos := auto.positions["BTCUSDT"]; pos == nil || pos.quantity != 1 {
		t.Fatalf("auto: position=%+v", pos)
	}
	auto.autoExitStep(ctx, orders, "BTCUSDT", stopAt(10), 100, ex)
	if len(ex.sells()) != 2 || auto.hasPosition("BTCUSDT") {
		t.Fatalf("auto: sells=%+v", ex.sells())
	}
}

// After a refused stop-loss a SELL signal must not put a limit order in the
// way of the retry.
func TestAutoSellSignalLeavesALatchedExitAlone(t *testing.T) {
	svc, _ := newSignalTestService(model.BotModeAuto)
	orders := newSignalOrderBook()
	now := signalClock(orders)
	ex := newExitExchange()
	ctx := context.Background()
	svc.signalTradeStep(ctx, orders, "BTCUSDT", "BUY", 1, 100, ex)
	ex.placeErr = errors.New("rejected")
	svc.autoExitStep(ctx, orders, "BTCUSDT", stopAt(5), 94, ex)
	if svc.signalTradeStep(ctx, orders, "BTCUSDT", "SELL", 1, 94, ex) || len(ex.sells()) != 1 {
		t.Fatalf("a SELL signal bypassed the exit: %+v", ex.sells())
	}
	*now = now.Add(exitRetryDelay)
	svc.autoExitStep(ctx, orders, "BTCUSDT", stopAt(5), 94, ex)
	if s := ex.sells(); len(s) != 2 || s[1].price != 0 || svc.hasPosition("BTCUSDT") {
		t.Fatalf("want the market exit retried, got %+v", s)
	}
}

func TestGridExitKeepsSellingALargeRest(t *testing.T) {
	svc, _, book, ex, _ := exitGrid(stopAt(10))
	ctx := context.Background()
	svc.gridStep(ctx, testGrid, book, 120, ex)
	ex.free = 0.4 // the rest is locked in another order
	svc.gridStep(ctx, testGrid, book, 100, ex)
	if book.position < 0.59 || book.exiting == "" {
		t.Fatalf("60%% unsold must not count as closed: position=%v", book.position)
	}
	ex.free = 0
	svc.gridStep(ctx, testGrid, book, 119, ex) // the exit goes on although the price came back
	if s := ex.sells(); len(s) != 2 || book.position != 0 {
		t.Fatalf("sells=%+v position=%v", s, book.position)
	}
}

func TestGridExitRetriesARefusedOrderAfterAWait(t *testing.T) {
	svc, _, book, ex, now := exitGrid(stopAt(10))
	ctx := context.Background()
	svc.gridStep(ctx, testGrid, book, 120, ex)
	ex.placeErr = errors.New("insufficient balance")
	svc.gridStep(ctx, testGrid, book, 100, ex)
	svc.gridStep(ctx, testGrid, book, 100, ex)
	if len(ex.sells()) != 1 || book.position != 1 {
		t.Fatalf("sells=%+v position=%v", ex.sells(), book.position)
	}
	*now = now.Add(exitRetryDelay)
	svc.gridStep(ctx, testGrid, book, 100, ex)
	if len(ex.sells()) != 2 || book.position != 0 {
		t.Fatalf("sells=%+v position=%v", ex.sells(), book.position)
	}
}

func TestGridExitIsNeverSentTwiceWhileItsOutcomeIsUnknown(t *testing.T) {
	svc, _, book, ex, now := exitGrid(stopAt(10))
	ctx := context.Background()
	svc.gridStep(ctx, testGrid, book, 120, ex)
	ex.placeErr = timeoutErr{}
	svc.gridStep(ctx, testGrid, book, 100, ex)
	ex.lookupErr = errors.New("lookup timed out")
	for i := 0; i < 3; i++ {
		*now = now.Add(exitRetryDelay)
		svc.gridStep(ctx, testGrid, book, 100, ex)
	}
	if len(ex.sells()) != 1 {
		t.Fatalf("exit re-sent blindly: %+v", ex.sells())
	}
	ex.lookupErr = nil
	ex.status[ex.sells()[0].id] = gridOrderReport{state: gridOrderFilled, executedQty: 1}
	svc.gridStep(ctx, testGrid, book, 100, ex)
	svc.gridStep(ctx, testGrid, book, 100, ex)
	if len(ex.sells()) != 1 || book.position != 0 || book.stoppedBy != model.ExitStopLoss {
		t.Fatalf("sells=%+v position=%v stoppedBy=%q", ex.sells(), book.position, book.stoppedBy)
	}
}

func TestGridStopLossCancelsAnOpenBuyFirst(t *testing.T) {
	svc, _, book, ex, _ := exitGrid(stopAt(10))
	ctx := context.Background()
	svc.gridStep(ctx, testGrid, book, 130, ex) // middle: nothing
	book.record("BUY", 1, 1)
	book.addCost(1, 125, "")
	ex.leaveNew = true
	svc.gridStep(ctx, testGrid, book, 120, ex) // BUY on level 0 stays open
	id := ex.orders[0].id
	ex.status[id] = gridOrderReport{state: gridOrderOpen}
	ex.leaveNew = false

	svc.gridStep(ctx, testGrid, book, 110, ex) // stop: cancel now, not after 15 minutes
	if len(ex.cancels) != 1 || len(ex.sells()) != 0 {
		t.Fatalf("cancels=%v sells=%+v", ex.cancels, ex.sells())
	}
	ex.status[id] = gridOrderReport{state: gridOrderDone}
	svc.gridStep(ctx, testGrid, book, 110, ex) // the cancel is confirmed
	svc.gridStep(ctx, testGrid, book, 110, ex) // the position is sold
	if s := ex.sells(); len(s) != 1 || s[0].quantity != 1 || book.position != 0 {
		t.Fatalf("sells=%+v position=%v", s, book.position)
	}
}

func TestGridExitTriesTheWholePositionWhenSizeIsUnknown(t *testing.T) {
	svc, _, book, ex, _ := exitGrid(stopAt(10))
	ctx := context.Background()
	svc.gridStep(ctx, testGrid, book, 120, ex)
	ex.sizeErr = errors.New("exchange info down")
	svc.gridStep(ctx, testGrid, book, 100, ex)
	if s := ex.sells(); len(s) != 1 || s[0].quantity != 1 {
		t.Fatalf("sells=%+v", s)
	}
}

func TestGridExitWithNothingFreeSaysSoAndKeepsThePosition(t *testing.T) {
	svc, rb, book, ex, _ := exitGrid(stopAt(10))
	ctx := context.Background()
	svc.gridStep(ctx, testGrid, book, 120, ex)
	ex.noFree = true
	svc.gridStep(ctx, testGrid, book, 100, ex)
	if len(ex.sells()) != 0 || book.position != 1 || activities(rb, "ORDER_FAILED") != 1 {
		t.Fatalf("sells=%+v position=%v", ex.sells(), book.position)
	}
}

func TestGridUsesTheRuleOfTheUserWhoStartedTheBot(t *testing.T) {
	svc := newGridTestService()
	store := &ruleStore{rules: map[string]model.StopLossTakeProfit{
		"owner:BTCUSDT": stopAt(5), "someone:BTCUSDT": stopAt(1),
	}}
	svc.SetExitRules(store)
	svc.runOwner = "owner"
	book := newGridBook(testGrid)
	ctx := context.Background()

	store.err = errors.New("database down")
	svc.refreshExitRule(ctx, "BTCUSDT", book)
	if ok, _ := book.check("BUY", 0, 1, 110); ok {
		t.Fatal("the grid must not buy before its stop-loss rule was read once")
	}
	store.err = nil
	svc.refreshExitRule(ctx, "BTCUSDT", book)
	if ok, _ := book.check("BUY", 0, 1, 110); !ok || book.rule.StopLossPercent != 5 {
		t.Fatalf("rule = %+v", book.rule)
	}
	store.err = errors.New("database down")
	svc.refreshExitRule(ctx, "BTCUSDT", book)
	if ok, _ := book.check("BUY", 0, 1, 110); !ok || book.rule.StopLossPercent != 5 {
		t.Fatal("a failed read must keep the last rule in force")
	}
}

func TestAutoExitUsesTheSavedRuleAtMarket(t *testing.T) {
	svc, rb := newSignalTestService(model.BotModeAuto)
	svc.runOwner = "owner"
	svc.SetExitRules(&ruleStore{rules: map[string]model.StopLossTakeProfit{"owner:BTCUSDT": stopAt(2)}})
	orders := newSignalOrderBook()
	signalClock(orders)
	ex := newExitExchange()
	ctx := context.Background()
	ex.fee = 0.001
	svc.signalTradeStep(ctx, orders, "BTCUSDT", "BUY", 1, 100, ex)

	rule := svc.autoExitRule(ctx, orders, "BTCUSDT", 0.05, 0.10)
	if rule.StopLossPercent != 2 || rule.TakeProfitPercent != 0 {
		t.Fatalf("the card decides, also what is off: %+v", rule)
	}
	svc.autoExitStep(ctx, orders, "BTCUSDT", rule, 98.5, ex)
	if len(ex.sells()) != 0 {
		t.Fatal("sold above the stop")
	}
	ex.free = 5 // the account also holds coins of the owner
	svc.autoExitStep(ctx, orders, "BTCUSDT", rule, 98, ex)
	if s := ex.sells(); len(s) != 1 || s[0].price != 0 || math.Abs(s[0].quantity-0.999) > 1e-12 {
		t.Fatalf("want one MARKET sell, got %+v", s)
	}
	if svc.hasPosition("BTCUSDT") || activities(rb, model.ExitStopLoss) != 1 {
		t.Fatal("the position must be closed")
	}
}

func TestAutoExitIsCarriedThroughAfterThePriceComesBack(t *testing.T) {
	svc, _ := newSignalTestService(model.BotModeAuto)
	orders := newSignalOrderBook()
	now := signalClock(orders)
	ex := newExitExchange()
	ctx := context.Background()
	svc.signalTradeStep(ctx, orders, "BTCUSDT", "BUY", 1, 100, ex)
	ex.placeErr = errors.New("rejected")
	svc.autoExitStep(ctx, orders, "BTCUSDT", stopAt(5), 94, ex)
	*now = now.Add(exitRetryDelay)
	svc.autoExitStep(ctx, orders, "BTCUSDT", stopAt(5), 99, ex)
	if len(ex.sells()) != 2 || svc.hasPosition("BTCUSDT") {
		t.Fatalf("sells=%+v", ex.sells())
	}
}

func TestAutoStopLossCancelsAnOpenSellOfASignal(t *testing.T) {
	svc, _ := newSignalTestService(model.BotModeAuto)
	orders := newSignalOrderBook()
	signalClock(orders)
	ex := newExitExchange()
	ctx := context.Background()
	svc.signalTradeStep(ctx, orders, "BTCUSDT", "BUY", 1, 100, ex)
	ex.leaveNew, ex.free, ex.gone = true, 1, true
	svc.signalTradeStep(ctx, orders, "BTCUSDT", "SELL", 1, 99, ex) // a limit the market left behind
	ex.leaveNew = false
	id := ex.sells()[0].id
	ex.status[id] = gridOrderReport{state: gridOrderOpen}
	svc.autoExitStep(ctx, orders, "BTCUSDT", stopAt(5), 90, ex)
	if len(ex.cancels) != 1 || len(ex.sells()) != 1 {
		t.Fatalf("cancels=%v sells=%+v", ex.cancels, ex.sells())
	}
	ex.status[id] = gridOrderReport{state: gridOrderDone, executedQty: 0.25}
	svc.autoExitStep(ctx, orders, "BTCUSDT", stopAt(5), 90, ex)
	if s := ex.sells(); len(s) != 2 || s[1].quantity != 0.75 || svc.hasPosition("BTCUSDT") {
		t.Fatalf("want only the unsold rest sold, got %+v", s)
	}
}
