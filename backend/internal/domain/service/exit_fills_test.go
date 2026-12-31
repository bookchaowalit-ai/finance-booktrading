package service

import (
	"context"
	"errors"
	"fmt"
	"math"
	"strings"
	"testing"
	"time"

	"trading-bot-system/backend/internal/adapter/exchange"
	"trading-bot-system/backend/internal/config"
	"trading-bot-system/backend/internal/domain/model"
	"trading-bot-system/backend/internal/port/input"
)

func TestGridStopLossSeesAPartlyFilledBuy(t *testing.T) {
	svc, _, book, ex, _ := exitGrid(stopAt(10))
	ctx := context.Background()
	ex.leaveNew = true
	svc.gridStep(ctx, testGrid, book, 120, ex) // BUY stays open
	ex.leaveNew = false
	id := ex.orders[0].id
	ex.status[id] = gridOrderReport{state: gridOrderOpen, executedQty: 0.5}

	svc.gridStep(ctx, testGrid, book, 100, ex) // learns the partial fill
	svc.gridStep(ctx, testGrid, book, 100, ex) // cancels the rest
	if len(ex.cancels) != 1 {
		t.Fatalf("cancels=%v", ex.cancels)
	}
	ex.status[id] = gridOrderReport{state: gridOrderDone, executedQty: 0.5}
	svc.gridStep(ctx, testGrid, book, 100, ex)
	svc.gridStep(ctx, testGrid, book, 100, ex)
	if s := ex.sells(); len(s) != 1 || s[0].quantity != 0.5 || book.position != 0 {
		t.Fatalf("sells=%+v position=%v", s, book.position)
	}
}

func TestGridStopLossUsesTheFillPrice(t *testing.T) {
	svc, _, book, ex, _ := exitGrid(stopAt(10))
	ctx := context.Background()
	ex.leaveNew = true
	svc.gridStep(ctx, testGrid, book, 120, ex) // submitted at 120
	ex.leaveNew = false
	ex.status[ex.orders[0].id] = gridOrderReport{state: gridOrderFilled, executedQty: 1, avgPrice: 110}
	svc.gridStep(ctx, testGrid, book, 120, ex)
	svc.gridStep(ctx, testGrid, book, 105, ex) // -12.5% of 120, -4.5% of 110
	if len(ex.sells()) != 0 {
		t.Fatalf("stopped on the submitted price: %+v", ex.sells())
	}
}

func TestGridDoesNotTradeOnAnotherExchangeWhileHolding(t *testing.T) {
	svc, _, book, ex, _ := exitGrid(model.StopLossTakeProfit{})
	book.record("BUY", 1, 1)
	book.addCost(1, 130, "binance_th")
	ex.placeResp.provider = "bitkub"
	svc.gridStep(context.Background(), testGrid, book, 110, ex) // buy band
	if len(ex.orders) != 0 || book.provider != "binance_th" {
		t.Fatalf("orders=%+v provider=%q", ex.orders, book.provider)
	}
}

func TestAutoChecksAnOpenBuyWithoutAPosition(t *testing.T) {
	svc, _ := newSignalTestService(model.BotModeAuto)
	orders := newSignalOrderBook()
	signalClock(orders)
	ex := newExitExchange()
	ctx := context.Background()
	ex.leaveNew = true
	svc.signalTradeStep(ctx, orders, "BTCUSDT", "BUY", 1, 100, ex)
	order := orders.pending["BTCUSDT"]
	svc.watchAutoPartialFill("BTCUSDT", order, stopAt(5), 90)
	ex.status[order.clientOrderID] = gridOrderReport{state: gridOrderDone, executedQty: 0.4, avgPrice: 99}
	svc.reconcileSignalOrder(ctx, orders, "BTCUSDT", order, ex)

	pos := svc.positions["BTCUSDT"]
	if pos == nil || pos.entryPrice != 99 || pos.quantity != 0.4 || pos.exiting != model.ExitStopLoss {
		t.Fatalf("position = %+v", pos)
	}
}

func TestAutoPriceCheckLooksUpOpenOrdersWithNoPosition(t *testing.T) {
	svc, _ := newSignalTestService(model.BotModeAuto)
	svc.isRunning = true
	orders := newSignalOrderBook()
	orders.pending["BTCUSDT"] = &gridPendingOrder{clientOrderID: "sig-x-1", side: "BUY", quantity: 1, price: 100}

	// No exchange is configured, so the lookup cannot decide: it must still
	// have been asked, and the order must stay pending.
	rb := svc.broadcaster.(*recordingBroadcaster)
	svc.checkStopLossTakeProfit(context.Background(), orders, input.SignalConfig{})
	if activities(rb, "RECONCILING") != 1 || orders.pending["BTCUSDT"] == nil {
		t.Fatalf("activities=%+v", rb.activities)
	}
}

// A partial buy that ends on one exchange must not be topped up on another:
// the exit would sell both on the first.
func TestAutoDoesNotBuyOnAnotherExchangeWhileHolding(t *testing.T) {
	svc, rb := newSignalTestService(model.BotModeAuto)
	orders := newSignalOrderBook()
	signalClock(orders)
	ex := newExitExchange()
	ctx := context.Background()
	ex.placeResp.provider = "binance"
	ex.leaveNew = true
	svc.signalTradeStep(ctx, orders, "BTCUSDT", "BUY", 1, 100, ex)
	ex.leaveNew = false
	ex.status[ex.orders[0].id] = gridOrderReport{state: gridOrderDone, executedQty: 0.4}
	ex.placeResp.provider = "binance_th"
	if svc.signalTradeStep(ctx, orders, "BTCUSDT", "BUY", 1, 100, ex) || len(ex.orders) != 1 {
		t.Fatalf("bought on a second exchange: %+v", ex.orders)
	}
	if pos := svc.positions["BTCUSDT"]; pos == nil || pos.quantity != 0.4 || pos.provider != "binance" || activities(rb, "WAITING") != 1 {
		t.Fatalf("position = %+v", pos)
	}
	svc.autoExitStep(ctx, orders, "BTCUSDT", stopAt(5), 90, ex)
	if s := ex.sells(); len(s) != 1 || s[0].provider != "binance" || s[0].quantity != 0.4 {
		t.Fatalf("sells = %+v", s)
	}
}

func TestAutoSellSignalAfterThePositionIsGoneSellsNothing(t *testing.T) {
	svc, _ := newSignalTestService(model.BotModeAuto)
	orders := newSignalOrderBook()
	signalClock(orders)
	ex := newExitExchange()
	ctx := context.Background()
	svc.signalTradeStep(ctx, orders, "BTCUSDT", "BUY", 1, 100, ex)
	ex.leaveNew, ex.step, ex.free, ex.gone = true, 0.01, 1, true
	svc.signalTradeStep(ctx, orders, "BTCUSDT", "SELL", 1, 99, ex)
	ex.leaveNew = false
	ex.status[ex.sells()[0].id] = gridOrderReport{state: gridOrderDone, executedQty: 0.995}
	svc.signalTradeStep(ctx, orders, "BTCUSDT", "SELL", 1, 99, ex)
	if len(ex.sells()) != 1 || svc.hasPosition("BTCUSDT") {
		t.Fatalf("sells = %+v", ex.sells())
	}
}

// Without a price a triggered exit still sells, and nothing else is placed.
func TestGridWithoutAPriceOnlyExits(t *testing.T) {
	svc, _, book, ex, _ := exitGrid(stopAt(5))
	svc.gridStep(context.Background(), testGrid, book, 0, ex)
	if len(ex.orders) != 0 {
		t.Fatalf("orders without a price: %+v", ex.orders)
	}
	book.record("BUY", 1, 1)
	book.addCost(1, 130, "")
	book.exiting = model.ExitStopLoss
	svc.gridStep(context.Background(), testGrid, book, 0, ex)
	if s := ex.sells(); len(s) != 1 || s[0].price != 0 || len(ex.orders) != 1 || book.position != 0 {
		t.Fatalf("orders = %+v", ex.orders)
	}
}

// Bitkub can drop a filled order from the open orders before the fill is in
// the history. One lookup that finds nothing must not lead to a second sale.
func TestAnOrderThatWasOpenIsNotGivenUpOnOneMiss(t *testing.T) {
	svc, _, book, ex, now := exitGrid(stopAt(5))
	ctx := context.Background()
	book.record("BUY", 1, 1)
	book.addCost(1, 130, "")
	book.pending = &gridPendingOrder{clientOrderID: "s", side: "SELL", quantity: 1, price: 140, submittedAt: *now}
	*now = now.Add(5 * time.Minute)
	ex.status["s"] = gridOrderReport{state: gridOrderNotFound}
	svc.gridStep(ctx, testGrid, book, 100, ex)
	svc.gridStep(ctx, testGrid, book, 100, ex)
	if len(ex.orders) != 0 || book.pending == nil {
		t.Fatalf("sold again after one miss: %+v", ex.orders)
	}
	ex.status["s"] = gridOrderReport{state: gridOrderFilled, executedQty: 1}
	svc.gridStep(ctx, testGrid, book, 100, ex)
	svc.gridStep(ctx, testGrid, book, 100, ex)
	if len(ex.orders) != 0 || book.position != 0 {
		t.Fatalf("orders=%+v position=%v", ex.orders, book.position)
	}
}

func TestAMissingOrderKeepsThePartItHadFilled(t *testing.T) {
	svc, _ := newSignalTestService(model.BotModeAuto)
	orders := newSignalOrderBook()
	now := signalClock(orders)
	ex := newExitExchange()
	ctx := context.Background()
	ex.leaveNew = true
	svc.signalTradeStep(ctx, orders, "BTCUSDT", "BUY", 1, 100, ex)
	order := orders.pending["BTCUSDT"]
	order.provider = "bitkub" // it forgets old orders; elsewhere the order is waited for
	ex.status[order.clientOrderID] = gridOrderReport{state: gridOrderOpen, executedQty: 0.4}
	svc.reconcileSignalOrder(ctx, orders, "BTCUSDT", order, ex)
	ex.status[order.clientOrderID] = gridOrderReport{state: gridOrderNotFound}
	svc.reconcileSignalOrder(ctx, orders, "BTCUSDT", order, ex)
	*now = now.Add(gridUnknownGrace)
	if _, final := svc.reconcileSignalOrder(ctx, orders, "BTCUSDT", order, ex); !final {
		t.Fatal("still pending")
	}
	if pos := svc.positions["BTCUSDT"]; pos == nil || pos.quantity != 0.4 {
		t.Fatalf("position = %+v", pos)
	}
}

func TestAutoWaitsForTheSavedRule(t *testing.T) {
	svc, _ := newSignalTestService(model.BotModeAuto)
	svc.runOwner = "owner"
	rules := &ruleStore{rules: map[string]model.StopLossTakeProfit{"owner:BTCUSDT": stopAt(20)}, err: errors.New("timeout")}
	svc.SetExitRules(rules)
	orders := newSignalOrderBook()
	signalClock(orders)
	ex := newExitExchange()
	ctx := context.Background()
	if svc.signalTradeStep(ctx, orders, "BTCUSDT", "BUY", 1, 100, ex) || len(ex.orders) != 0 {
		t.Fatal("bought without knowing the rule")
	}
	if r := svc.autoExitRule(ctx, orders, "BTCUSDT", 0.05, 0.10); r.ExitReason(100, 100, 94) != "" {
		t.Fatalf("the start parameters must not stand in for an unread rule: %+v", r)
	}
	rules.err = nil
	svc.signalTradeStep(ctx, orders, "BTCUSDT", "BUY", 1, 100, ex)
	rules.err = errors.New("timeout")
	r := svc.autoExitRule(ctx, orders, "BTCUSDT", 0.05, 0.10)
	if !svc.hasPosition("BTCUSDT") || r.ExitReason(100, 100, 94) != "" || r.ExitReason(100, 100, 79) == "" {
		t.Fatalf("rule = %+v", r)
	}
}

// A rest below the smallest lot cannot be sold: the exit ends.
func TestAnExitOfDustEnds(t *testing.T) {
	svc, _, book, ex, _ := exitGrid(stopAt(5))
	ctx := context.Background()
	book.record("BUY", 1, 0.001)
	book.addCost(0.001, 130, "")
	ex.noFree, ex.step = true, 0.01
	svc.gridStep(ctx, testGrid, book, 100, ex)
	if len(ex.orders) != 0 || book.position != 0 {
		t.Fatalf("grid position = %v", book.position)
	}

	auto, _ := newSignalTestService(model.BotModeAuto)
	orders := newSignalOrderBook()
	signalClock(orders)
	auto.signalTradeStep(ctx, orders, "BTCUSDT", "BUY", 0.001, 100, ex)
	auto.autoExitStep(ctx, orders, "BTCUSDT", stopAt(5), 90, ex)
	if auto.hasPosition("BTCUSDT") || len(ex.sells()) != 0 {
		t.Fatal("auto keeps a position it can never sell")
	}
}

// The price of a tick is read before the order lookup. If the market fell
// through the buy in between, that price is no profit.
func TestGridTakesNoProfitAtAPriceFromBeforeTheBuy(t *testing.T) {
	svc, _, book, ex, now := exitGrid(model.StopLossTakeProfit{TakeProfitPercent: 10, Enabled: true})
	ctx := context.Background()
	book.pending = &gridPendingOrder{clientOrderID: "b", side: "BUY", level: 1, quantity: 1, price: 130, submittedAt: *now}
	ex.status["b"] = gridOrderReport{state: gridOrderFilled, executedQty: 1}
	svc.gridStep(ctx, testGrid, book, 150, ex)
	if book.exiting != "" || book.position != 1 {
		t.Fatalf("exiting=%q position=%v", book.exiting, book.position)
	}
	svc.gridStep(ctx, testGrid, book, 150, ex) // a price from after the fill
	if s := ex.sells(); len(s) != 1 || s[0].price != 0 {
		t.Fatalf("sells = %+v", s)
	}
}

func TestAutoKeepsAStopThatTriggeredOnASecondBuy(t *testing.T) {
	svc, _ := newSignalTestService(model.BotModeAuto)
	orders := newSignalOrderBook()
	signalClock(orders)
	ex := newExitExchange()
	ctx := context.Background()
	svc.signalTradeStep(ctx, orders, "BTCUSDT", "BUY", 1, 100, ex)
	order := &gridPendingOrder{clientOrderID: "b2", side: "BUY", quantity: 1, price: 100, stopReason: model.ExitStopLoss}
	svc.applySignalReport(ctx, orders, "BTCUSDT", order, gridOrderReport{state: gridOrderDone, executedQty: 0.5})
	if pos := svc.positions["BTCUSDT"]; pos.quantity != 1.5 || pos.exiting != model.ExitStopLoss {
		t.Fatalf("position = %+v", pos)
	}
}

// A second buy raises the average cost, not the market: with the price still
// above the trailing stop, nothing is sold.
func TestGridSecondBuyDoesNotTriggerTheTrailingStop(t *testing.T) {
	svc, _, book, ex, now := exitGrid(model.StopLossTakeProfit{TrailingStop: true, TrailingStopPercent: 5, Enabled: true})
	ctx := context.Background()
	book.record("BUY", 1, 1)
	book.addCost(1, 100, "")
	book.peak = 120
	book.pending = &gridPendingOrder{clientOrderID: "b2", side: "BUY", level: 2, quantity: 1, price: 119, submittedAt: *now}
	ex.status["b2"] = gridOrderReport{state: gridOrderFilled, executedQty: 1}
	svc.gridStep(ctx, testGrid, book, 119, ex)
	if book.exiting != "" || book.position != 2 {
		t.Fatalf("exiting=%q position=%v", book.exiting, book.position)
	}
	book.pending = &gridPendingOrder{clientOrderID: "s", side: "SELL", quantity: 1, price: 140, submittedAt: *now}
	ex.status["s"] = gridOrderReport{state: gridOrderOpen}
	svc.gridStep(ctx, testGrid, book, 113, ex) // below 114: now it does
	if book.exiting == "" {
		t.Fatal("the trailing stop must still work")
	}
}

// The stop of the coins already held is not put off by a fill in the same tick.
func TestGridTrailingStopHoldsWhileAnotherBuyFills(t *testing.T) {
	svc, _, book, ex, now := exitGrid(model.StopLossTakeProfit{TrailingStop: true, TrailingStopPercent: 10, TakeProfitPercent: 5, Enabled: true})
	book.record("BUY", 1, 1)
	book.addCost(1, 95, "")
	book.peak = 120
	book.pending = &gridPendingOrder{clientOrderID: "b2", side: "BUY", level: 2, quantity: 1, price: 105, submittedAt: *now}
	ex.status["b2"] = gridOrderReport{state: gridOrderFilled, executedQty: 1}
	svc.gridStep(context.Background(), testGrid, book, 107, ex)
	if book.exiting == "" || book.exiting == model.ExitTakeProfit || book.rule.TakeProfitPercent != 5 {
		t.Fatalf("exiting=%q rule=%+v", book.exiting, book.rule)
	}
}

// The stop on an open second buy looks at the whole position, which it sells.
func TestAutoPartialSecondBuyIsJudgedWithThePosition(t *testing.T) {
	svc, _ := newSignalTestService(model.BotModeAuto)
	svc.positions = map[string]*positionInfo{"BTCUSDT": {entryPrice: 100, quantity: 0.4, peakPrice: 120}}
	order := &gridPendingOrder{side: "BUY", quantity: 0.4, price: 120, executedQty: 0.1, avgPrice: 120, avgQty: 0.1}
	svc.watchAutoPartialFill("BTCUSDT", order, stopAt(5), 112) // bought at 104 on average
	if order.stopReason != "" {
		t.Fatalf("stop on a profitable position: %s", order.stopReason)
	}
	svc.watchAutoPartialFill("BTCUSDT", order, stopAt(5), 98)
	if order.stopReason != model.ExitStopLoss {
		t.Fatalf("reason = %q", order.stopReason)
	}
}

// A price from before the buy filled cannot stop it out either.
func TestGridDoesNotStopANewBuyAtAnOlderPrice(t *testing.T) {
	svc, _, book, ex, now := exitGrid(stopAt(5))
	book.pending = &gridPendingOrder{clientOrderID: "b", side: "BUY", level: 1, quantity: 1, price: 100, submittedAt: *now}
	ex.status["b"] = gridOrderReport{state: gridOrderFilled, executedQty: 1}
	svc.gridStep(context.Background(), testGrid, book, 90, ex)
	if book.exiting != "" || book.position != 1 {
		t.Fatalf("exiting=%q position=%v", book.exiting, book.position)
	}
	svc.gridStep(context.Background(), testGrid, book, 90, ex) // still 90 after the fill
	if s := ex.sells(); len(s) != 1 {
		t.Fatalf("sells = %+v", s)
	}
}

func TestStoppingCancelsTheOpenBuy(t *testing.T) {
	svc, _, book, ex, now := exitGrid(stopAt(5))
	svc.orderLookup = func(string) gridExchange { return ex }
	buy := &gridPendingOrder{clientOrderID: "b", side: "BUY", level: 1, quantity: 1, price: 100, submittedAt: *now, provider: "binance"}
	book.pending = buy
	ex.status["b"] = gridOrderReport{state: gridOrderOpen}
	open := map[string]*gridPendingOrder{testGrid.symbol: buy}
	svc.closeOrders(open)
	left := func() int { l, _ := svc.leftOrders(context.Background()); return len(l) }
	if len(ex.cancels) != 1 || left() != 1 {
		t.Fatalf("cancels=%v left=%d", ex.cancels, left())
	}
	if err := svc.Start(context.Background(), nil); !errors.Is(err, input.ErrOrderOpen) {
		t.Fatalf("a new run started beside an order of the last one: %v", err)
	}
	ex.status["b"] = gridOrderReport{state: gridOrderDone}
	svc.reconcileUnresolved(true, nil)
	if left() != 0 {
		t.Fatalf("left = %d", left())
	}
}

func TestBitkubHasNoGridExit(t *testing.T) {
	svc, _, book, ex, _ := exitGrid(stopAt(5))
	book.position, book.cost, book.provider = 1, 100, "bitkub"
	svc.gridStep(context.Background(), testGrid, book, 50, ex)
	if s := ex.sells(); len(s) != 0 || book.exiting != "" {
		t.Fatalf("sells=%+v exiting=%q", s, book.exiting)
	}
}

// After a restart only the stored record knows of the order.
func TestStartKnowsTheOrderOfAnEarlierProcess(t *testing.T) {
	repo := &unresolvedStoreRepo{}
	first := NewBotService(repo, &MockRedisPublisher{}, &MockWebSocketBroadcaster{})
	book := newGridBook(testGrid)
	fixedClock(book)
	ex := newScriptedExchange()
	ex.placeResp = gridOrderReport{state: gridOrderOpen}
	first.gridStep(context.Background(), testGrid, book, 110, ex)
	if len(repo.orders) != 1 {
		t.Fatalf("records %v", repo.orders)
	}
	restarted := NewBotService(repo, &MockRedisPublisher{}, &MockWebSocketBroadcaster{})
	restarted.orderLookup = func(string) gridExchange { return &lookupStub{err: errors.New("down")} }
	var gate *input.OrdersLeftError
	if err := restarted.Start(context.Background(), &input.BotStartParams{BotMode: "SIGNAL", CheckedOrders: []string{"another"}}); !errors.As(err, &gate) {
		t.Fatalf("start = %v", err)
	}
	if err := restarted.Start(context.Background(), &input.BotStartParams{BotMode: "SIGNAL", CheckedOrders: []string{gate.Orders[0].ClientOrderID}}); err != nil {
		t.Fatal(err)
	}
	if len(repo.orders) != 0 {
		t.Fatalf("records %v", repo.orders)
	}
	_ = restarted.Stop(context.Background())
}

// One late "no such order" after a minute without answers is not proof.
func TestALostExitIsNotSentAgainOnOneMiss(t *testing.T) {
	now := time.Now()
	sell := &gridPendingOrder{side: "SELL", unknown: true, submittedAt: now.Add(-2 * gridUnknownGrace)}
	if sell.gone(now) || !sell.gone(now.Add(gridUnknownGrace)) {
		t.Fatal("a sell must be missing for the whole grace")
	}
}

func TestStartNamesALateFillOnce(t *testing.T) {
	svc, _ := newSignalTestService(model.BotModeAuto)
	svc.orderLookup = func(string) gridExchange {
		return &lookupStub{report: gridOrderReport{state: gridOrderFilled, executedQty: 0.5}}
	}
	svc.isRunning = false
	svc.parkUnknownOrders("BTCUSDT", unknownOrder("sig-x-1", 0))
	if err := svc.Start(context.Background(), &input.BotStartParams{BotMode: "SIGNAL"}); !errors.Is(err, input.ErrLateFills) {
		t.Fatalf("start = %v", err)
	}
	if err := svc.Start(context.Background(), &input.BotStartParams{BotMode: "SIGNAL"}); err != nil {
		t.Fatal(err)
	}
	_ = svc.Stop(context.Background())
}

// Coins of an open buy count in the average before the held ones are judged.
func TestAutoJudgesHeldAndOpenBuyTogether(t *testing.T) {
	svc, _ := newSignalTestService(model.BotModeAuto)
	orders := newSignalOrderBook()
	orders.pending["BTCUSDT"] = &gridPendingOrder{clientOrderID: "b", side: "BUY", quantity: 2, price: 80, executedQty: 1}
	pos := positionInfo{entryPrice: 100, quantity: 1, provider: "binance"}
	svc.positions["BTCUSDT"] = &pos
	svc.checkAutoPositions(context.Background(), orders, input.SignalConfig{StopLossPct: 0.1, TakeProfitPct: 1}, map[string]positionInfo{"BTCUSDT": pos}, nil, nil)
	if svc.positions["BTCUSDT"].exiting != "" {
		t.Fatal("judged by half of the coins")
	}
}

// Coins sold by hand are not waited for: a later deposit is not the bot's.
func TestCoinsSoldByHandEndTheExit(t *testing.T) {
	svc, _ := newSignalTestService(model.BotModeGrid)
	book := newGridBook(testGrid)
	now := time.Now()
	book.now = func() time.Time { return now }
	book.position, book.cost, book.provider, book.exiting, book.boughtAt = 1, 100, "binance", model.ExitStopLoss, now
	ex := newExitExchange()
	ex.noFree, ex.gone, ex.step = true, true, 0.001
	svc.gridStep(context.Background(), testGrid, book, 80, ex)
	if book.position != 1 {
		t.Fatal("right after the buy the balance may lag")
	}
	now = now.Add(2 * balanceLag)
	svc.gridStep(context.Background(), testGrid, book, 80, ex)
	ex.noFree, ex.gone = false, false // a deposit
	now = now.Add(time.Minute)
	svc.gridStep(context.Background(), testGrid, book, 80, ex)
	if book.position != 0 || len(ex.sells()) != 0 {
		t.Fatalf("position=%v sells=%v", book.position, ex.sells())
	}
}

// Other keys sell the position only once they find its buy.
func TestOtherKeysMustFindTheBuy(t *testing.T) {
	svc, _ := newSignalTestService(model.BotModeGrid)
	book := newGridBook(testGrid)
	now := time.Now()
	book.now = func() time.Time { return now }
	book.position, book.cost, book.provider, book.exiting = 1, 100, "binance", model.ExitStopLoss
	book.proof = buyProof{clientOrderID: "grid-r-1-0ld0ld", account: "0ld0ld"}
	ex := newExitExchange()
	ex.keys = "nnnnnn"
	ex.lookupErr = errors.New("other keys")
	svc.gridStep(context.Background(), testGrid, book, 80, ex)
	if len(ex.sells()) != 0 {
		t.Fatal("sold on an account that may be another")
	}
	ex.lookupErr = nil
	ex.status["grid-r-1-0ld0ld"] = gridOrderReport{state: gridOrderFilled, executedQty: 1}
	now = now.Add(time.Minute)
	svc.gridStep(context.Background(), testGrid, book, 80, ex)
	if len(ex.sells()) != 1 || exchange.OrderAccount(ex.sells()[0].id) != "nnnnnn" {
		t.Fatalf("sells=%v", ex.sells())
	}
}

// A lookup that fails must not keep the open buy alive under a stop.
func TestStopCancelsTheBuyWithoutALookup(t *testing.T) {
	svc, _ := newSignalTestService(model.BotModeGrid)
	book := newGridBook(testGrid)
	book.exiting = model.ExitStopLoss
	book.pending = &gridPendingOrder{clientOrderID: "b", side: "BUY", quantity: 2, price: 100, executedQty: 1, cancelNow: true, submittedAt: time.Now()}
	ex := newExitExchange()
	ex.lookupErr = errors.New("down")
	svc.gridStep(context.Background(), testGrid, book, 80, ex)
	if len(ex.cancels) != 1 {
		t.Fatalf("cancels=%v", ex.cancels)
	}
}

// The peak a just-found fill brings does not judge the price from before it.
func TestAnOldPriceIsNotJudgedByANewPeak(t *testing.T) {
	svc, _ := newSignalTestService(model.BotModeGrid)
	book := newGridBook(testGrid)
	book.position, book.cost, book.peak, book.provider = 1, 100, 110, "binance"
	book.rule = model.StopLossTakeProfit{Enabled: true, TrailingStop: true, TrailingStopPercent: 5}
	book.pending = &gridPendingOrder{clientOrderID: "b", side: "BUY", quantity: 1, price: 120, provider: "binance", submittedAt: time.Now()}
	ex := newExitExchange()
	ex.status["b"] = gridOrderReport{state: gridOrderFilled, executedQty: 1, avgPrice: 120}
	svc.gridStep(context.Background(), testGrid, book, 105, ex)
	if book.position != 2 || book.exiting != "" {
		t.Fatalf("position=%v exiting=%q", book.position, book.exiting)
	}
}

func TestOnlyMissesInARowCount(t *testing.T) {
	svc, _ := newSignalTestService(model.BotModeGrid)
	book := newGridBook(testGrid)
	now := time.Now()
	book.now = func() time.Time { return now }
	order := &gridPendingOrder{clientOrderID: "s", side: "SELL", exit: true, unknown: true, quantity: 1, submittedAt: now}
	book.pending = order
	ex := newExitExchange()
	ex.status["s"] = gridOrderReport{state: gridOrderNotFound}
	svc.reconcileGridOrder(context.Background(), testGrid, book, ex)
	ex.lookupErr = errors.New("down")
	now = now.Add(gridUnknownGrace)
	svc.reconcileGridOrder(context.Background(), testGrid, book, ex)
	ex.lookupErr = nil
	svc.reconcileGridOrder(context.Background(), testGrid, book, ex)
	if book.pending != order {
		t.Fatal("two misses around an outage gave the sell up")
	}
}

// A revoked key: also with the new one the lost exit waits for the user.
func TestALostExitIsNotSentAgainWithNewKeys(t *testing.T) {
	svc, _ := newSignalTestService(model.BotModeGrid)
	book := newGridBook(testGrid)
	now := time.Now()
	book.now = func() time.Time { return now }
	book.position, book.cost, book.provider, book.exiting = 1, 100, "binance", model.ExitStopLoss
	book.proof = buyProof{clientOrderID: "grid-r-1-oldold", account: "newnew"} // confirmed at the start of the tick
	order := &gridPendingOrder{clientOrderID: "grid-r-2-oldold", side: "SELL", exit: true, unknown: true, quantity: 1, provider: "binance", submittedAt: now}
	book.pending = order
	ex := newExitExchange()
	ex.keys, ex.lookupErr = "newnew", exchange.ErrOtherKeys
	svc.gridStep(context.Background(), testGrid, book, 80, ex)
	now = now.Add(gridUnknownGrace)
	svc.gridStep(context.Background(), testGrid, book, 80, ex)
	if book.pending != order || len(ex.sells()) != 0 {
		t.Fatal("the lost exit was given up")
	}
}

// Prices seen with keys that are not proven do not trigger the stop.
func TestNoStopByThePriceOfOtherKeys(t *testing.T) {
	svc, _ := newSignalTestService(model.BotModeAuto)
	svc.exchangeManager = exchange.NewExchangeManager(&config.ExchangeConfig{APIKeys: map[string]*config.ExchangeAPIKey{}}, nil)
	pos := positionInfo{entryPrice: 100, quantity: 1, provider: "binance", proof: buyProof{clientOrderID: "sig-r-1-oldold", account: "oldold"}}
	svc.positions["BTCUSDT"] = &pos
	svc.checkAutoPositions(context.Background(), newSignalOrderBook(), input.SignalConfig{StopLossPct: 0.1}, map[string]positionInfo{"BTCUSDT": pos}, svc.exchangeManager.Snapshot(), nil)
	if svc.positions["BTCUSDT"].exiting != "" || svc.positions["BTCUSDT"].proof.account != "oldold" {
		t.Fatal("judged with keys that are not proven")
	}
}

// After a cancel without a clear answer a miss does not clear the order.
func TestAnUnsureCancelIsNotForgotten(t *testing.T) {
	repo := &unresolvedStoreRepo{}
	svc := NewBotService(repo, &MockRedisPublisher{}, &MockWebSocketBroadcaster{})
	ex := newExitExchange()
	ex.cancelErr = errors.New("timeout")
	ex.status["b"] = gridOrderReport{state: gridOrderNotFound}
	svc.orderLookup = func(string) gridExchange { return ex }
	svc.isRunning = false
	svc.closeOrders(map[string]*gridPendingOrder{"BTCUSDT": {clientOrderID: "b", side: "BUY", unknown: true, submittedAt: time.Now().Add(-time.Hour)}})
	svc.reconcileUnresolved(true, nil)
	if left, _ := svc.leftOrders(context.Background()); len(left) != 1 {
		t.Fatalf("left=%v", left)
	}
	// Nor after a restart.
	restarted := NewBotService(repo, &MockRedisPublisher{}, &MockWebSocketBroadcaster{})
	restarted.orderLookup = svc.orderLookup
	restarted.reconcileUnresolved(true, nil)
	if left, _ := restarted.leftOrders(context.Background()); len(left) != 1 || time.Since(left[0].SubmittedAt) < time.Minute {
		t.Fatalf("after a restart left=%v", left)
	}
}

// The user's confirmation is for orders nobody can find, not for an open one.
func TestAnOpenOrderCannotBeConfirmedAway(t *testing.T) {
	repo := &unresolvedStoreRepo{}
	svc := NewBotService(repo, &MockRedisPublisher{}, &MockWebSocketBroadcaster{})
	ex := newExitExchange()
	ex.cancelErr = errors.New("down")
	ex.status["b"] = gridOrderReport{state: gridOrderOpen}
	svc.orderLookup = func(string) gridExchange { return ex }
	svc.parkUnknownOrders("BTCUSDT", unknownOrder("b", time.Hour))
	if err := svc.Start(context.Background(), &input.BotStartParams{BotMode: "SIGNAL", CheckedOrders: []string{"b"}}); !errors.Is(err, input.ErrOrderOpen) {
		t.Fatalf("start = %v", err)
	}
}

// The history lacks the sell, but may be late: the stop is not sent again.
func TestALostExitWithoutABalanceIsNotSentAgain(t *testing.T) {
	svc, _ := newSignalTestService(model.BotModeGrid)
	book := newGridBook(testGrid)
	now := time.Now()
	book.now = func() time.Time { return now }
	book.position, book.cost, book.provider, book.exiting = 1, 100, "binance", model.ExitStopLoss
	ex := newExitExchange()
	ex.sizeErr, ex.placeErr = errors.New("down"), exchange.ErrOrderStateUnknown
	svc.gridStep(context.Background(), testGrid, book, 80, ex)
	ex.sizeErr, ex.status[ex.orders[0].id] = nil, gridOrderReport{state: gridOrderNotFound}
	for i := 0; i < 5; i++ {
		now = now.Add(gridUnknownGrace)
		svc.gridStep(context.Background(), testGrid, book, 80, ex)
	}
	if len(ex.sells()) != 1 || book.position != 1 {
		t.Fatalf("sells=%v", ex.sells())
	}
}

// The exchange had the order: one miss at stop does not make it never placed.
func TestAKnownOrderIsNotForgottenOnAMiss(t *testing.T) {
	svc, _ := newSignalTestService(model.BotModeAuto)
	ex := newExitExchange()
	ex.status["b"] = gridOrderReport{state: gridOrderNotFound}
	svc.orderLookup = func(string) gridExchange { return ex }
	svc.isRunning = false
	svc.closeOrders(map[string]*gridPendingOrder{"BTCUSDT": {clientOrderID: "b", side: "BUY", submittedAt: time.Now().Add(-time.Hour)}})
	svc.reconcileUnresolved(true, nil)
	if left, _ := svc.leftOrders(context.Background()); len(left) != 1 {
		t.Fatalf("left=%v", left)
	}
	ex.status["b"] = gridOrderReport{state: gridOrderFilled, executedQty: 1}
	if fills, _, _ := svc.reconcileUnresolved(true, nil); len(fills) != 1 {
		t.Fatalf("fills=%v", fills)
	}
}

// A cancel during the run is on record before it is sent.
func TestACancelDuringTheRunIsRemembered(t *testing.T) {
	repo := &unresolvedStoreRepo{}
	svc := NewBotService(repo, &MockRedisPublisher{}, &MockWebSocketBroadcaster{})
	ex := newExitExchange()
	book := newGridBook(testGrid)
	order := &gridPendingOrder{clientOrderID: "b", side: "BUY", quantity: 1, price: 100, submittedAt: time.Now().Add(-time.Hour), cancelNow: true}
	svc.cancelStaleGridOrder(context.Background(), testGrid, book, order, ex)
	restarted := NewBotService(repo, &MockRedisPublisher{}, &MockWebSocketBroadcaster{})
	ex.status["b"] = gridOrderReport{state: gridOrderNotFound}
	restarted.orderLookup = func(string) gridExchange { return ex }
	restarted.reconcileUnresolved(true, nil)
	if left, _ := restarted.leftOrders(context.Background()); len(left) != 1 {
		t.Fatalf("left=%v", left)
	}
}

// A buy that is confirmed while Stop cancels the run is told to the user.
func TestABuyConfirmedDuringStopIsReported(t *testing.T) {
	svc, rb := newSignalTestService(model.BotModeAuto)
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	svc.recordSignalFill(ctx, newSignalOrderBook(), "BTCUSDT", &gridPendingOrder{side: "BUY", price: 100}, 1)
	if activities(rb, "STOPPED") != 1 {
		t.Fatal("the coins of the last buy were not reported")
	}
}

// Another bot sold the same coin on the account meanwhile. That says nothing of
// this sell: it stays open until the exchange shows it.
func TestALostExitIsNotJudgedByTheBalance(t *testing.T) {
	svc, _, book, ex, now := exitGrid(stopAt(5))
	book.position, book.cost, book.provider, book.exiting = 1, 100, "binance", model.ExitStopLoss
	ex.free, ex.gone, ex.placeErr = 5, true, exchange.ErrOrderStateUnknown
	svc.gridStep(context.Background(), testGrid, book, 80, ex)
	ex.status[ex.orders[0].id] = gridOrderReport{state: gridOrderNotFound}
	ex.free, ex.placeErr = 4, nil
	for i := 0; i < 3; i++ {
		*now = now.Add(gridUnknownGrace)
		svc.gridStep(context.Background(), testGrid, book, 80, ex)
	}
	if len(ex.sells()) != 1 || book.position != 1 {
		t.Fatalf("sells=%v position=%v", ex.sells(), book.position)
	}
	ex.status[ex.orders[0].id] = gridOrderReport{state: gridOrderFilled, executedQty: 1}
	svc.gridStep(context.Background(), testGrid, book, 80, ex)
	if len(ex.sells()) != 1 || book.position != 0 {
		t.Fatalf("sells=%v position=%v", ex.sells(), book.position)
	}
}

// All of a position of one smallest lot left the account.
func TestOneMissingLotEndsThePosition(t *testing.T) {
	if !worthMissing(0.001, 0.001) || worthMissing(0.0009, 0.001) || worthMissing(0, 0) {
		t.Fatal("wrong size taken for missing")
	}
}

// The exit is on record before the exchange is asked for its size.
func TestATriggeredExitIsStoredBeforeTheSale(t *testing.T) {
	repo := &positionStoreRepo{}
	ex := newExitExchange()
	svc := storeService(repo, ex)
	book := newGridBook(testGrid)
	book.position, book.cost, book.provider, book.exiting = 1, 100, "binance", model.ExitStopLoss
	ex.placeErr = errors.New("rejected")
	svc.gridStep(context.Background(), testGrid, book, 80, ex)
	if _, resumed := resumeGrid(t, repo, ex); resumed.exiting != model.ExitStopLoss {
		t.Fatalf("resumed %+v", resumed)
	}
}

// After a sale without an answer, a stop or an ordinary one, only the user's
// word goes on: also after a restart.
func TestALostSaleWaitsForTheUsersWord(t *testing.T) {
	for _, exit := range []bool{true, false} {
		for _, sold := range []bool{true, false} {
			for _, lookupErr := range []error{nil, exchange.ErrMayBeRenamed} {
				ex := newExitExchange()
				ex.status["s"], ex.lookupErr = gridOrderReport{state: gridOrderNotFound}, lookupErr
				svc := storeService(&positionStoreRepo{}, ex)
				order := &gridPendingOrder{clientOrderID: "s", side: "SELL", exit: exit, unknown: true, cancelUnsure: true, quantity: 1, price: 140, provider: "binance", submittedAt: time.Now().Add(-time.Hour)}
				states := map[stateKey]storedState{{model.BotModeGrid, testGrid.symbol}: {Quantity: 1, Cost: 100, Pending: storeOrder(order)}}
				mine, _, follow, err := svc.splitStates(context.Background(), states, model.BotModeGrid, testGrid.symbol, nil)
				if err != nil || !follow["s"] || mine[testGrid.symbol].Pending == nil {
					t.Fatalf("start: follow=%v err=%v", follow, err)
				}
				book := newGridBook(testGrid)
				now := time.Now()
				book.now = func() time.Time { return now }
				book.position, book.cost, book.provider, book.rule, book.pending = 1, 100, "binance", stopAt(5), order
				step := func() {
					now = now.Add(gridUnknownGrace)
					svc.gridStep(context.Background(), testGrid, book, 80, ex)
				}
				for i := 0; i < 5; i++ {
					step()
				}
				if len(ex.sells()) != 0 || book.pending != order || len(svc.ordersToAnswer()) != 1 {
					t.Fatalf("sells=%v asked=%v", ex.sells(), svc.ordersToAnswer())
				}
				if err := svc.AnswerOrder("other", sold, 0); !errors.Is(err, input.ErrOrderNotAsked) {
					t.Fatalf("err=%v", err)
				}
				if err := svc.AnswerOrder("s", sold, 0); err != nil {
					t.Fatal(err)
				}
				step()
				ex.lookupErr = nil
				step()
				want := 1 // the stop goes on
				if sold {
					want = 0
				}
				if len(ex.sells()) != want || book.position != 0 || len(svc.ordersToAnswer()) != 0 {
					t.Fatalf("exit=%v sold=%v sells=%v position=%v", exit, sold, ex.sells(), book.position)
				}
			}
		}
	}
}

// What the exchange shows counts more than what the user said.
func TestTheExchangeOverrulesTheUsersWord(t *testing.T) {
	ex := newExitExchange()
	svc, _ := newSignalTestService(model.BotModeGrid)
	order := &gridPendingOrder{clientOrderID: "s", side: "SELL", exit: true, unknown: true, quantity: 1, provider: "binance", submittedAt: time.Now().Add(-time.Hour)}
	ex.status["s"] = gridOrderReport{state: gridOrderNotFound}
	if _, err := svc.lookupOrder(context.Background(), ex, "BTCUSDT", order, nil); !errors.Is(err, errOrderUnsure) {
		t.Fatalf("err=%v", err)
	}
	if err := svc.AnswerOrder("s", false, 0); err != nil {
		t.Fatal(err)
	}
	ex.status["s"] = gridOrderReport{state: gridOrderFilled, executedQty: 1}
	if report, err := svc.lookupOrder(context.Background(), ex, "BTCUSDT", order, nil); err != nil || report.state != gridOrderFilled {
		t.Fatalf("report=%+v err=%v", report, err)
	}
}

// A lost buy and a cancelled one that looks like it: the user's word lets the
// stop of the coins behind it go on.
func TestALostBuyMayBeSettledByTheUser(t *testing.T) {
	for _, filled := range []bool{true, false} {
		ex := newExitExchange()
		ex.lookupErr = exchange.ErrMayBeRenamed
		svc, _ := newSignalTestService(model.BotModeGrid)
		book := newGridBook(testGrid)
		now := time.Now()
		book.now = func() time.Time { return now }
		book.position, book.cost, book.provider, book.exiting = 1, 100, "binance", model.ExitStopLoss
		book.pending = &gridPendingOrder{clientOrderID: "b", side: "BUY", unknown: true, quantity: 1, price: 100, provider: "binance", submittedAt: now.Add(-time.Hour)}
		svc.gridStep(context.Background(), testGrid, book, 80, ex)
		if asked := svc.ordersToAnswer(); len(asked) != 1 || asked[0].Side != "BUY" || len(ex.sells()) != 0 {
			t.Fatalf("asked=%v", asked)
		}
		if err := svc.AnswerOrder("b", filled, 0); err != nil {
			t.Fatal(err)
		}
		svc.gridStep(context.Background(), testGrid, book, 80, ex)
		ex.lookupErr = nil
		svc.gridStep(context.Background(), testGrid, book, 80, ex)
		want := 1.0
		if filled {
			want = 2 * (1 - exchange.AssumedFeeRate/2)
		}
		if s := ex.sells(); len(s) != 1 || math.Abs(s[0].quantity-want) > 1e-6 || book.position != 0 {
			t.Fatalf("filled=%v sells=%v position=%v", filled, s, book.position)
		}
	}
}

// An answer counts only for the account it was asked about.
func TestAnAnswerIsForOneAccount(t *testing.T) {
	ex := newExitExchange()
	ex.keys = "aaaaaa"
	ex.status["s"] = gridOrderReport{state: gridOrderNotFound}
	svc, _ := newSignalTestService(model.BotModeGrid)
	order := &gridPendingOrder{clientOrderID: "s", side: "SELL", exit: true, unknown: true, quantity: 1, provider: "binance", submittedAt: time.Now().Add(-time.Hour)}
	look := func() error {
		_, err := svc.lookupOrder(context.Background(), ex, "BTCUSDT", order, nil)
		return err
	}
	_ = look()
	// Other keys in use now: nothing to answer.
	svc.exchangeManager = exchange.NewExchangeManager(&config.ExchangeConfig{APIKeys: map[string]*config.ExchangeAPIKey{"binance": {APIKey: "other"}}}, nil)
	if err := svc.AnswerOrder("s", false, 0); !errors.Is(err, input.ErrOrderNotAsked) || len(svc.ordersToAnswer()) != 0 {
		t.Fatalf("err=%v", err)
	}
	// Keys that changed after the answer: it is asked again.
	svc.exchangeManager = nil
	if err := svc.AnswerOrder("s", false, 0); err != nil {
		t.Fatal(err)
	}
	ex.keys = "bbbbbb"
	if err := look(); !errors.Is(err, errOrderUnsure) {
		t.Fatalf("err=%v", err)
	}
	// And the order of an account whose keys are gone takes no answer at all.
	if err := svc.AnswerOrder("s", false, 0); err != nil {
		t.Fatal(err)
	}
	ex.lookupErr = exchange.ErrOtherKeys
	_ = look()
	ex.lookupErr = nil
	if err := look(); !errors.Is(err, errOrderUnsure) {
		t.Fatalf("err=%v", err)
	}
}

// The user is told when what an earlier run left is on the account of old keys.
func TestStartNamesOrdersOfOldKeys(t *testing.T) {
	repo := &unresolvedStoreRepo{}
	svc := NewBotService(repo, &MockRedisPublisher{}, &MockWebSocketBroadcaster{})
	svc.exchangeManager = exchange.NewExchangeManager(&config.ExchangeConfig{APIKeys: map[string]*config.ExchangeAPIKey{"binance": {APIKey: "new"}}}, nil)
	ex := newExitExchange()
	ex.lookupErr = exchange.ErrOtherKeys
	svc.orderLookup = func(string) gridExchange { return ex }
	now := svc.exchangeManager.AccountTag("binance")
	for _, tc := range []struct {
		account string
		old     bool
	}{{"oldold", true}, {now, false}} {
		order := unknownOrder("grid-r-1-"+tc.account, time.Hour)
		order.provider = "binance"
		svc.unresolved = nil
		svc.parkUnknownOrders("BTCUSDT", order)
		var left *input.OrdersLeftError
		if err := svc.Start(context.Background(), &input.BotStartParams{BotMode: "SIGNAL"}); !errors.As(err, &left) || strings.Contains(left.Detail, "OLD KEYS") || strings.Contains(left.Detail, "old keys") != tc.old {
			t.Fatalf("%s: err=%v", tc.account, err)
		}
	}
}

// A cancelled order that looks like it, seen with other keys, asks nothing.
func TestALookalikeOfAnotherAccountAsksNothing(t *testing.T) {
	ex := newExitExchange()
	ex.lookupErr = fmt.Errorf("%w: %w", exchange.ErrOtherKeys, exchange.ErrMayBeRenamed)
	ex.keys = "newnew"
	svc, _ := newSignalTestService(model.BotModeGrid)
	order := &gridPendingOrder{clientOrderID: "grid-r-2-oldold", side: "SELL", exit: true, unknown: true, quantity: 1, provider: "binance", submittedAt: time.Now().Add(-time.Hour)}
	for account, want := range map[string]int{"oldold": 0, "newnew": 1} { // "newnew": proven to be the same account
		proof := buyProof{clientOrderID: "grid-r-1-oldold", account: account}
		if _, err := svc.lookupOrder(context.Background(), ex, "BTCUSDT", order, &proof); err == nil || len(svc.ordersToAnswer()) != want {
			t.Fatalf("%s: err=%v asked=%v", account, err, svc.ordersToAnswer())
		}
		svc.asked = nil
	}
}

// The last answer about an order can leave out the fill an earlier one had.
func TestALastAnswerDoesNotLoseAFill(t *testing.T) {
	for _, side := range []string{"SELL", "BUY"} {
		ex := newExitExchange()
		ex.status["o"] = gridOrderReport{state: gridOrderDone}
		svc, _ := newSignalTestService(model.BotModeGrid)
		order := &gridPendingOrder{clientOrderID: "o", side: side, quantity: 1, provider: "binance", submittedAt: time.Now().Add(-time.Hour)}
		order.note(gridOrderReport{state: gridOrderOpen, executedQty: 0.4, avgPrice: 90})
		order.note(gridOrderReport{state: gridOrderOpen, executedQty: 0.2, avgPrice: 80}) // an old answer
		if order.executedQty != 0.4 || order.fillPrice() != 90 {
			t.Fatalf("order=%+v", order)
		}
		report, err := svc.lookupOrder(context.Background(), ex, "BTCUSDT", order, nil)
		if err != nil || report.executedQty != 0.4 || (report.baseFee > 0) != (side == "BUY") {
			t.Fatalf("%s: report=%+v err=%v", side, report, err)
		}
	}
}

// A crash with a sale unanswered, then Stop: the sale stays on record, so that
// the kill switch does not report the bot as contained.
func TestASaleWithoutAnAnswerIsNotForgottenByStop(t *testing.T) {
	for _, crash := range []bool{true, false} {
		repo := &unresolvedStoreRepo{}
		ex := newExitExchange()
		ex.status["x"] = gridOrderReport{state: gridOrderNotFound}
		svc := NewBotService(repo, &MockRedisPublisher{}, &MockWebSocketBroadcaster{})
		svc.orderLookup = func(string) gridExchange { return ex }
		sale := &gridPendingOrder{clientOrderID: "x", side: "SELL", exit: true, quantity: 1, unknown: true, provider: "binance", submittedAt: time.Now().Add(-time.Hour)}
		if err := svc.noteSubmission(context.Background(), "BTCUSDT", sale); err != nil {
			t.Fatal(err)
		}
		if crash {
			svc = NewBotService(repo, &MockRedisPublisher{}, &MockWebSocketBroadcaster{})
			svc.orderLookup = func(string) gridExchange { return ex }
		} else {
			svc.parkUnknownOrders("BTCUSDT", sale)
		}
		left := func() []model.UnresolvedOrder {
			svc.reconcileUnresolved(true, nil)
			left, _ := svc.leftOrders(context.Background())
			return left
		}
		if l := left(); len(l) != 1 || time.Since(l[0].SubmittedAt) < time.Minute {
			t.Fatalf("crash=%v left=%v", crash, l)
		}
		ex.status["x"] = gridOrderReport{state: gridOrderFilled, executedQty: 1}
		if l := left(); len(l) != 0 {
			t.Fatalf("crash=%v answered, left=%v", crash, l)
		}
	}
}

// A part that filled is told by the user: only the rest goes on.
func TestAPartOfALostSaleIsSettledByTheUser(t *testing.T) {
	ex := newExitExchange()
	svc, _ := newSignalTestService(model.BotModeGrid)
	book := newGridBook(testGrid)
	now := time.Now()
	book.now = func() time.Time { return now }
	book.position, book.cost, book.provider, book.exiting = 1, 100, "binance", model.ExitStopLoss
	book.pending = &gridPendingOrder{clientOrderID: "s", side: "SELL", exit: true, unknown: true, quantity: 1, price: 100, provider: "binance", submittedAt: now.Add(-time.Hour)}
	ex.status["s"] = gridOrderReport{state: gridOrderNotFound}
	svc.gridStep(context.Background(), testGrid, book, 80, ex)
	for _, part := range []float64{-1, 1.5, math.NaN()} {
		if err := svc.AnswerOrder("s", true, part); !errors.Is(err, input.ErrOrderPart) {
			t.Fatalf("part %v: %v", part, err)
		}
	}
	if err := svc.AnswerOrder("s", false, 0.4); !errors.Is(err, input.ErrOrderPart) {
		t.Fatalf("a part of nothing: %v", err)
	}
	if err := svc.AnswerOrder("s", true, 0.4); err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 3; i++ {
		now = now.Add(exitRetryDelay)
		svc.gridStep(context.Background(), testGrid, book, 80, ex)
	}
	if s := ex.sells(); len(s) != 1 || math.Abs(s[0].quantity-0.6) > 1e-9 || book.position != 0 {
		t.Fatalf("sells=%v position=%v", s, book.position)
	}
}

// The stop is reached while a buy got no answer and cannot be looked up.
func TestAnExitCancelsABuyWithoutAnAnswer(t *testing.T) {
	buy := func() *gridPendingOrder {
		return &gridPendingOrder{clientOrderID: "b", side: "BUY", unknown: true, quantity: 1, price: 95, provider: "binance", submittedAt: time.Now()}
	}
	ex := newExitExchange()
	ex.lookupErr = errors.New("down")
	svc, _ := newSignalTestService(model.BotModeGrid)
	book := newGridBook(testGrid)
	book.position, book.cost, book.provider, book.rule, book.pending = 1, 100, "binance", stopAt(5), buy()
	svc.gridStep(context.Background(), testGrid, book, 80, ex)
	if len(ex.cancels) != 1 || len(ex.sells()) != 0 {
		t.Fatalf("grid cancels=%v sells=%v", ex.cancels, ex.sells())
	}

	ex = newExitExchange()
	ex.lookupErr = errors.New("down")
	auto, _ := newSignalTestService(model.BotModeAuto)
	orders := newSignalOrderBook()
	auto.positions["BTCUSDT"] = &positionInfo{entryPrice: 100, quantity: 1, provider: "binance"}
	orders.pending["BTCUSDT"] = buy()
	auto.autoExitStep(context.Background(), orders, "BTCUSDT", stopAt(5), 80, ex)
	if len(ex.cancels) != 1 || len(ex.sells()) != 0 {
		t.Fatalf("auto cancels=%v sells=%v", ex.cancels, ex.sells())
	}
}

// The buy a stop cancelled can fill in part, and show late.
func TestABuyCancelledByAStopIsNotForgottenOnOneMiss(t *testing.T) {
	ex := newExitExchange()
	ex.lookupErr = errors.New("down")
	svc, _ := newSignalTestService(model.BotModeGrid)
	book := newGridBook(testGrid)
	now := time.Now()
	book.now = func() time.Time { return now }
	book.position, book.cost, book.provider, book.rule = 1, 100, "binance", stopAt(5)
	book.pending = &gridPendingOrder{clientOrderID: "b", side: "BUY", unknown: true, quantity: 1, price: 95, provider: "binance", submittedAt: now.Add(-time.Hour)}
	step := func() { svc.gridStep(context.Background(), testGrid, book, 80, ex) }
	step()
	ex.lookupErr, ex.status["b"] = nil, gridOrderReport{state: gridOrderNotFound}
	step()
	if book.pending == nil || len(ex.sells()) != 0 {
		t.Fatal("forgotten on one miss")
	}
	ex.status["b"] = gridOrderReport{state: gridOrderDone, executedQty: 0.4}
	step()
	step()
	if s := ex.sells(); len(s) != 1 || math.Abs(s[0].quantity-1.4) > 1e-9 {
		t.Fatalf("sells = %+v", s)
	}
}

// Given up at last, it does not hold up the stop, but it stays on record.
func TestABuyLostAfterItsCancelStaysOnRecord(t *testing.T) {
	ex := newExitExchange()
	ex.status["b"] = gridOrderReport{state: gridOrderNotFound}
	svc, _ := newSignalTestService(model.BotModeGrid)
	book := newGridBook(testGrid)
	now := time.Now()
	book.now = func() time.Time { return now }
	book.position, book.cost, book.provider, book.rule = 1, 100, "binance", stopAt(5)
	order := &gridPendingOrder{clientOrderID: "b", side: "BUY", unknown: true, cancelUnsure: true, quantity: 1, price: 95, provider: "binance", submittedAt: now.Add(-time.Hour)}
	book.pending = order
	for range 3 {
		svc.gridStep(context.Background(), testGrid, book, 80, ex)
		now = now.Add(gridUnknownGrace)
	}
	if s := ex.sells(); len(s) != 1 || s[0].quantity != 1 {
		t.Fatalf("the stop of the known coins waits: %+v", s)
	}
	left, err := svc.unresolvedOrderList(context.Background())
	if err != nil || len(left) != 1 || left[0].ClientOrderID != "b" || !left[0].CancelUnsure {
		t.Fatalf("forgotten: %+v %v", left, err)
	}
}

// No lot rules, and the balance says that all coins are locked: nothing is sent.
func TestAnExitDoesNotGuessWhenAllCoinsAreLocked(t *testing.T) {
	svc, _, book, ex, _ := exitGrid(stopAt(5))
	book.position, book.cost, book.provider = 1, 100, "binance"
	ex.sizeErr, ex.gone = errors.New("exchange info down"), true
	svc.gridStep(context.Background(), testGrid, book, 80, ex)
	if len(ex.orders) != 0 || book.position != 1 {
		t.Fatalf("orders=%v position=%v", ex.orders, book.position)
	}
}
