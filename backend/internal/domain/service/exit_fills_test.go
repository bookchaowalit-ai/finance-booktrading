package service

import (
	"context"
	"testing"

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
	ex.leaveNew, ex.step = true, 0.01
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
