package service

import (
	"context"
	"errors"
	"math"
	"testing"
	"time"

	"trading-bot-system/backend/internal/adapter/exchange"
	"trading-bot-system/backend/internal/domain/model"
)

func lostBuy(now time.Time) *gridPendingOrder {
	return &gridPendingOrder{clientOrderID: "b", side: "BUY", unknown: true, cancelUnsure: true, quantity: 1, price: 95, provider: "binance", submittedAt: now.Add(-time.Hour)}
}

// lostGrid is a grid whose stop closed the known coin after its open buy got lost.
func lostGrid(t *testing.T) (*BotServiceImpl, *gridBook, *exitExchange, func()) {
	t.Helper()
	ex := newExitExchange()
	ex.status["b"] = gridOrderReport{state: gridOrderNotFound}
	svc, _ := newSignalTestService(model.BotModeGrid)
	book := newGridBook(testGrid)
	now := time.Now()
	book.now = func() time.Time { return now }
	book.position, book.cost, book.provider, book.rule = 1, 100, "binance", stopAt(5)
	book.pending = lostBuy(now)
	tick := func() {
		svc.gridStep(context.Background(), testGrid, book, 80, ex)
		svc.followLostGrid(context.Background(), testGrid, book, ex)
		now = now.Add(gridUnknownGrace)
	}
	for range 4 {
		tick()
	}
	if s := ex.sells(); len(s) != 1 || s[0].quantity != 1 || book.stoppedBy == "" || len(book.lost) != 1 {
		t.Fatalf("sells=%+v stoppedBy=%q lost=%d", s, book.stoppedBy, len(book.lost))
	}
	return svc, book, ex, tick
}

func onRecord(t *testing.T, svc *BotServiceImpl) int {
	t.Helper()
	left, err := svc.unresolvedOrderList(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	return len(left)
}

// What a lost buy had bought shows after the stop: it is sold like the rest.
func TestALostBuyThatShowsAfterTheStopIsSoldToo(t *testing.T) {
	svc, book, ex, tick := lostGrid(t)
	if onRecord(t, svc) != 1 {
		t.Fatal("not on record while it is lost")
	}
	ex.status["b"] = gridOrderReport{state: gridOrderDone, executedQty: 0.4}
	tick()
	if book.position != 0.4 || book.exiting != model.ExitStopLoss || onRecord(t, svc) != 0 || len(book.lost) != 0 {
		t.Fatalf("position=%v exiting=%q record=%d", book.position, book.exiting, onRecord(t, svc))
	}
	tick()
	tick()
	if s := ex.sells(); len(s) != 2 || math.Abs(s[1].quantity-0.4) > 1e-9 || book.position != 0 || book.stoppedBy == "" {
		t.Fatalf("sells=%+v position=%v stoppedBy=%q", s, book.position, book.stoppedBy)
	}
}

// Found open after all, it is cancelled and not booked before it is final.
func TestALostBuyFoundOpenIsCancelled(t *testing.T) {
	svc, book, ex, tick := lostGrid(t)
	cancels := len(ex.cancels)
	ex.status["b"] = gridOrderReport{state: gridOrderOpen, executedQty: 0.1}
	tick()
	if len(ex.cancels) != cancels+1 || book.position != 0 || onRecord(t, svc) != 1 {
		t.Fatalf("cancels=%v position=%v", ex.cancels, book.position)
	}
	ex.lookupErr = errors.New("down")
	tick()
	ex.lookupErr, ex.status["b"] = nil, gridOrderReport{state: gridOrderDone, executedQty: 0.1}
	tick()
	if math.Abs(book.position-0.1) > 1e-9 || onRecord(t, svc) != 0 {
		t.Fatalf("position=%v record=%d", book.position, onRecord(t, svc))
	}
}

// Without a fill nothing is booked, and the record goes.
func TestALostBuyThatBoughtNothingIsSettled(t *testing.T) {
	svc, book, ex, tick := lostGrid(t)
	ex.status["b"] = gridOrderReport{state: gridOrderDone}
	tick()
	if book.position != 0 || book.exiting != "" || onRecord(t, svc) != 0 || len(book.lost) != 0 {
		t.Fatalf("position=%v exiting=%q lost=%d", book.position, book.exiting, len(book.lost))
	}
}

// Coins of one exchange do not join a position on another.
func TestALostBuyWaitsForAPositionElsewhere(t *testing.T) {
	_, book, ex, tick := lostGrid(t)
	book.position, book.cost, book.provider, book.stoppedBy, book.rule = 1, 80, "binance_th", "", model.StopLossTakeProfit{}
	ex.status["b"] = gridOrderReport{state: gridOrderDone, executedQty: 0.4}
	tick()
	if book.position != 1 || len(book.lost) != 1 {
		t.Fatalf("position=%v lost=%d", book.position, len(book.lost))
	}
	// Open there after all: it must not go on filling meanwhile.
	cancels := len(ex.cancels)
	ex.status["b"] = gridOrderReport{state: gridOrderOpen, executedQty: 0.4}
	tick()
	if len(ex.cancels) != cancels+1 || ex.cancelOn[cancels] != "binance" || book.position != 1 {
		t.Fatalf("cancels=%v position=%v", ex.cancels, book.position)
	}
}

func TestALostAutoBuyJoinsItsPosition(t *testing.T) {
	for name, c := range map[string]struct {
		held    bool
		exiting string
	}{"sold by its stop": {false, model.ExitStopLoss}, "a new position": {true, ""}} {
		ex := newExitExchange()
		svc, _ := newSignalTestService(model.BotModeAuto)
		orders := newSignalOrderBook()
		now := time.Now()
		orders.now = func() time.Time { return now }
		svc.positions["BTCUSDT"] = &positionInfo{entryPrice: 100, quantity: 1, provider: "binance", exiting: model.ExitStopLoss}
		order := lostBuy(now)
		orders.pending["BTCUSDT"] = order
		for range 2 {
			svc.reconcileSignalOrder(context.Background(), orders, "BTCUSDT", order, ex)
			now = now.Add(gridUnknownGrace)
		}
		if len(orders.lost["BTCUSDT"]) != 1 || orders.pending["BTCUSDT"] != nil {
			t.Fatalf("%s: lost=%v", name, orders.lost)
		}
		delete(svc.positions, "BTCUSDT")
		want := 0.4
		if c.held {
			svc.positions["BTCUSDT"] = &positionInfo{entryPrice: 90, quantity: 2, provider: "binance"}
			want = 2.4
		}
		ex.status["b"] = gridOrderReport{state: gridOrderDone, executedQty: 0.4}
		svc.followLostAuto(context.Background(), orders, "BTCUSDT", ex)
		if pos := svc.positions["BTCUSDT"]; pos == nil || math.Abs(pos.quantity-want) > 1e-9 || pos.exiting != c.exiting || len(orders.lost) != 0 {
			t.Errorf("%s: %+v lost=%v", name, pos, orders.lost)
		}
	}
}

// refExitExchange also tells which account its keys are of.
type refExitExchange struct {
	*exitExchange
	ref string
}

func (e *refExitExchange) account(string) string                     { return e.keys }
func (e *refExitExchange) accountRef(context.Context, string) string { return e.ref }

// New keys that do not find the buy are still proven by the account they are of.
func TestNewKeysOfTheSameAccountAreProvenByIt(t *testing.T) {
	for ref, want := range map[string]bool{"acct-1": true, "acct-2": false, "": false} {
		ex := &refExitExchange{newExitExchange(), "acct-1"}
		ex.keys = "oldold"
		svc := storeService(&positionStoreRepo{}, ex.exitExchange)
		book := newGridBook(testGrid)
		book.position, book.proof = 1, buyProof{clientOrderID: "grid-r-1-oldold", account: "oldold"}
		if !svc.confirmAccount(context.Background(), "BTCTHB", "binance_th", &book.proof, ex) {
			t.Fatal("its own keys were refused")
		}
		proof := book.state(nil).proof() // a restart keeps it
		ex.keys, ex.ref, ex.lookupErr = "newnew", ref, exchange.ErrOtherKeys
		if got := svc.confirmAccount(context.Background(), "BTCTHB", "binance_th", &proof, ex); got != want {
			t.Errorf("%q: got %v", ref, got)
		}
	}
}

// The fill of a buy that is still open elsewhere will be the position.
func TestALostAutoBuyWaitsForAnOpenBuyElsewhere(t *testing.T) {
	ex := newExitExchange()
	ex.status["b"] = gridOrderReport{state: gridOrderDone, executedQty: 0.4}
	svc, _ := newSignalTestService(model.BotModeAuto)
	orders := newSignalOrderBook()
	orders.lost["BTCUSDT"] = []*gridPendingOrder{lostBuy(time.Now())}
	orders.pending["BTCUSDT"] = &gridPendingOrder{clientOrderID: "c", side: "BUY", quantity: 1, provider: "binance_th"}
	svc.followLostAuto(context.Background(), orders, "BTCUSDT", ex)
	if svc.positions["BTCUSDT"] != nil || len(orders.lost["BTCUSDT"]) != 1 {
		t.Fatalf("position=%+v", svc.positions["BTCUSDT"])
	}
}

// Two lost buys that filled on two exchanges are two positions, one after the other.
func TestLostBuysOfTwoExchangesDoNotMix(t *testing.T) {
	svc, book, ex, tick := lostGrid(t)
	other := lostBuy(time.Now())
	other.clientOrderID, other.provider = "c", "binance_th"
	book.lost = append(book.lost, other)
	ex.status["b"] = gridOrderReport{state: gridOrderDone, executedQty: 0.4}
	ex.status["c"] = gridOrderReport{state: gridOrderDone, executedQty: 0.7}
	tick()
	if book.position != 0.4 || book.provider != "binance" || len(book.lost) != 1 || book.lost[0] != other {
		t.Fatalf("position=%v on %s lost=%v", book.position, book.provider, book.lost)
	}
	for range 4 {
		tick()
	}
	s := ex.sells()
	if len(s) != 3 || s[1].quantity != 0.4 || s[1].provider != "binance" || s[2].quantity != 0.7 || s[2].provider != "binance_th" || book.position != 0 {
		t.Fatalf("sells=%+v", s)
	}
	_ = svc
}

// Nor do the coins of two accounts on one exchange.
func TestALostBuyDoesNotJoinAPositionOfAnotherAccount(t *testing.T) {
	ex := &refExitExchange{newExitExchange(), ""}
	ex.keys = "accta1"
	ex.status["b"] = gridOrderReport{state: gridOrderDone, executedQty: 0.4}
	svc, _ := newSignalTestService(model.BotModeAuto)
	orders := newSignalOrderBook()
	orders.lost["BTCUSDT"] = []*gridPendingOrder{lostBuy(time.Now())}
	svc.positions["BTCUSDT"] = &positionInfo{entryPrice: 90, quantity: 2, provider: "binance", proof: buyProof{clientOrderID: "sig-r-1-acctb1", account: "acctb1"}}
	svc.followLostAuto(context.Background(), orders, "BTCUSDT", ex)
	if pos := svc.positions["BTCUSDT"]; pos.quantity != 2 || pos.proof.account != "acctb1" || len(orders.lost["BTCUSDT"]) != 1 {
		t.Fatalf("%+v", pos)
	}
}

// "Filled" without a quantity is all of it, whatever an earlier look saw.
func TestALostBuyThatFilledAfterAPartIsBookedWhole(t *testing.T) {
	_, book, ex, tick := lostGrid(t)
	ex.status["b"] = gridOrderReport{state: gridOrderOpen, executedQty: 0.2}
	tick()
	ex.status["b"] = gridOrderReport{state: gridOrderFilled}
	tick()
	if math.Abs(book.position-1) > 0.01 {
		t.Fatalf("position=%v", book.position)
	}
}
