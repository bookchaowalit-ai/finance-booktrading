package service

import (
	"context"
	"errors"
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

// A revoked key: the new one finds the buy, so its miss of the exit counts.
func TestALostExitIsSentAgainWithNewKeys(t *testing.T) {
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
	order.ownedBefore, ex.free, ex.gone = 1, 1, true
	svc.gridStep(context.Background(), testGrid, book, 80, ex)
	now = now.Add(gridUnknownGrace)
	svc.gridStep(context.Background(), testGrid, book, 80, ex)
	if book.pending != nil {
		t.Fatal("the lost exit blocks for good")
	}
}

// The exchange does not find the sell, but its coins left the account.
func TestALostExitThatSoldIsNotSentAgain(t *testing.T) {
	svc, _ := newSignalTestService(model.BotModeGrid)
	book := newGridBook(testGrid)
	now := time.Now()
	book.now = func() time.Time { return now }
	book.position, book.cost, book.provider, book.exiting = 1, 100, "binance", model.ExitStopLoss
	ex := newExitExchange()
	ex.free, ex.gone, ex.placeErr = 5, true, exchange.ErrOrderStateUnknown // 4 more coins of the owner
	svc.gridStep(context.Background(), testGrid, book, 80, ex)
	ex.status[ex.orders[0].id] = gridOrderReport{state: gridOrderNotFound}
	ex.free = 4
	for i := 0; i < 5; i++ {
		now = now.Add(gridUnknownGrace)
		svc.gridStep(context.Background(), testGrid, book, 80, ex)
	}
	if len(ex.sells()) != 1 || book.position != 0 {
		t.Fatalf("sells=%v position=%v", ex.sells(), book.position)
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

// Cancelled after a part was sold, and not found any more: only the rest is sold.
func TestALostSellThatSoldAPart(t *testing.T) {
	svc, _ := newSignalTestService(model.BotModeGrid)
	book := newGridBook(testGrid)
	now := time.Now()
	book.now = func() time.Time { return now }
	book.position, book.cost, book.provider, book.exiting = 1, 100, "binance", model.ExitStopLoss
	ex := newExitExchange()
	ex.free, ex.gone, ex.step, ex.placeErr = 5, true, 0.001, exchange.ErrOrderStateUnknown
	svc.gridStep(context.Background(), testGrid, book, 80, ex)
	ex.status[ex.orders[0].id] = gridOrderReport{state: gridOrderNotFound}
	ex.free = 4.6
	for i := 0; i < 5; i++ {
		now = now.Add(gridUnknownGrace)
		svc.gridStep(context.Background(), testGrid, book, 80, ex)
	}
	if s := ex.sells(); len(s) != 2 || s[1].quantity < 0.599 || s[1].quantity > 0.601 {
		t.Fatalf("sells=%v", s)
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

// The order history lacks the sell, so it never arrived: the stop is sent again.
func TestALostExitWithoutABalanceIsSentAgain(t *testing.T) {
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
	if len(ex.sells()) != 2 || book.position != 0 {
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

// An ordinary sell whose answer was lost sold: the stop does not sell it again.
func TestALostGridSellIsNotSoldAgainByTheStop(t *testing.T) {
	svc, _, book, ex, now := exitGrid(stopAt(5))
	book.position, book.cost, book.provider = 1, 100, ex.currentProvider()
	ex.free, ex.gone, ex.step, ex.placeErr = 5, true, 0.001, exchange.ErrOrderStateUnknown
	grid := testGrid
	grid.quantity = 1
	svc.submitGridOrder(context.Background(), grid, book, sellWithBalance(book, ex), ex)
	ex.status[ex.orders[0].id] = gridOrderReport{state: gridOrderNotFound}
	ex.free = 4
	for i := 0; i < 5; i++ {
		*now = now.Add(gridUnknownGrace)
		svc.gridStep(context.Background(), grid, book, 50, ex)
	}
	if len(ex.sells()) != 1 || book.position != 0 {
		t.Fatalf("sells=%v position=%v", ex.sells(), book.position)
	}
}

// The grid reads the balance before an ordinary sell, and waits without it.
func TestAGridSellKnowsTheBalanceBeforeIt(t *testing.T) {
	for _, down := range []string{"", "rules", "balance"} {
		svc, _, book, ex, _ := exitGrid(stopAt(5))
		book.position, book.cost, book.provider = testGrid.quantity, 100*testGrid.quantity, ex.currentProvider()
		ex.free, ex.gone, ex.placeErr = 5, true, exchange.ErrOrderStateUnknown
		switch down {
		case "rules":
			ex.sizeErr = errors.New("down")
		case "balance":
			ex.gone = false // the rules are known, the balance is not
		}
		svc.gridStep(context.Background(), testGrid, book, testGrid.upperPrice-1, ex)
		if down != "" && len(ex.orders) != 0 {
			t.Fatalf("sold without knowing the balance: %v", ex.orders)
		}
		if down == "" && (book.pending == nil || book.pending.ownedBefore != 5) {
			t.Fatalf("orders=%v pending=%+v", ex.orders, book.pending)
		}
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

func sellWithBalance(book *gridBook, ex *exitExchange) *gridPendingOrder {
	return &gridPendingOrder{clientOrderID: book.nextClientOrderID(), side: "SELL", quantity: 1, price: 110,
		submittedAt: book.now(), provider: ex.currentProvider(), ownedBefore: ex.free, dust: ex.step}
}

// An Auto sell waits like the grid's while the balance cannot be read.
func TestAnAutoSellWaitsForTheBalance(t *testing.T) {
	for _, known := range []bool{false, true} {
		svc, _ := newSignalTestService(model.BotModeAuto)
		svc.positions["BTCUSDT"] = &positionInfo{entryPrice: 100, quantity: 1, provider: "binance"}
		ex := newExitExchange()
		ex.free, ex.gone, ex.step = 1, known, 0.001
		svc.signalTradeStep(context.Background(), newSignalOrderBook(), "BTCUSDT", "SELL", 1, 110, ex)
		if sold := len(ex.sells()) == 1; sold != known {
			t.Fatalf("known=%v sells=%v", known, ex.sells())
		}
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
