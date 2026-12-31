package service

import (
	"context"
	"errors"
	"maps"
	"strings"
	"testing"
	"time"

	"trading-bot-system/backend/internal/adapter/exchange"
	"trading-bot-system/backend/internal/domain/model"
	"trading-bot-system/backend/internal/domain/repository"
	"trading-bot-system/backend/internal/port/input"
	"trading-bot-system/backend/internal/port/output"
)

// positionStoreRepo persists positions and submissions, shared between two
// service instances to simulate a backend restart.
type positionStoreRepo struct {
	unresolvedStoreRepo
	rows    map[stateKey][]byte
	saveErr error
	dropErr error
}

func (r *positionStoreRepo) SavePosition(ctx context.Context, mode, symbol string, state []byte) error {
	r.umu.Lock()
	defer r.umu.Unlock()
	if r.saveErr != nil {
		return r.saveErr
	}
	if r.rows == nil {
		r.rows = map[stateKey][]byte{}
	}
	r.rows[stateKey{model.BotMode(mode), symbol}] = state
	return nil
}

func (r *positionStoreRepo) DeletePosition(ctx context.Context, mode, symbol string) error {
	r.umu.Lock()
	defer r.umu.Unlock()
	if r.dropErr != nil {
		return r.dropErr
	}
	delete(r.rows, stateKey{model.BotMode(mode), symbol})
	return nil
}

func (r *positionStoreRepo) ListPositions(ctx context.Context) (out []model.StoredPosition, err error) {
	r.umu.Lock()
	defer r.umu.Unlock()
	for key, state := range r.rows {
		out = append(out, model.StoredPosition{Mode: string(key.mode), Symbol: key.symbol, State: state})
	}
	return out, nil
}

func storeService(repo *positionStoreRepo, ex gridExchange) *BotServiceImpl {
	svc := NewBotService(repo, &MockRedisPublisher{}, &MockWebSocketBroadcaster{})
	svc.positions = map[string]*positionInfo{}
	svc.orderLookup = func(string) gridExchange { return ex }
	return svc
}

// resumeGrid is what Start does with the stored grid position of testGrid.
func resumeGrid(t *testing.T, repo *positionStoreRepo, ex gridExchange) (*BotServiceImpl, *gridBook) {
	t.Helper()
	svc := storeService(repo, ex)
	ctx := context.Background()
	states, err := svc.loadStates(ctx)
	if err != nil {
		t.Fatal(err)
	}
	unsure, err := svc.unsureOrders(ctx, states)
	if err != nil {
		t.Fatal(err)
	}
	mine, _, _, err := svc.splitStates(ctx, states, model.BotModeGrid, testGrid.symbol, unsure)
	if err != nil {
		t.Fatal(err)
	}
	book := newGridBook(testGrid)
	book.rule = stopAt(10)
	book.resume(mine[testGrid.symbol], testGrid.gridLevels)
	return svc, book
}

func TestGridStopLossWorksAfterARestart(t *testing.T) {
	repo := &positionStoreRepo{}
	ctx := context.Background()
	ex := newExitExchange()
	ex.placeResp.provider = "binance"
	first := storeService(repo, ex)
	book := newGridBook(testGrid)
	first.gridStep(ctx, testGrid, book, 110, ex)
	if book.position != 1 || len(repo.orders) != 0 {
		t.Fatalf("position=%v records=%v", book.position, repo.orders)
	}

	svc, resumed := resumeGrid(t, repo, ex)
	if resumed.position != 1 || resumed.cost != 110 || resumed.provider != "binance" || resumed.proof.clientOrderID != ex.orders[0].id || len(resumed.heldLevels) != 1 {
		t.Fatalf("resumed %+v", resumed)
	}
	svc.gridStep(ctx, testGrid, resumed, 90, ex)
	if s := ex.sells(); len(s) != 1 || s[0].quantity != 1 || resumed.position != 0 {
		t.Fatalf("sells=%+v position=%v", s, resumed.position)
	}
	// Only the stop itself stays stored: it keeps a restarted grid from buying.
	states, err := svc.loadStates(ctx)
	if st := states[stateKey{model.BotModeGrid, testGrid.symbol}]; err != nil || st.holds() || st.StoppedBy != model.ExitStopLoss {
		t.Fatalf("stored %+v err=%v", states, err)
	}
}

// The process dies after the order was sent and before the answer came.
func TestABuyInFlightAtTheRestartIsFollowed(t *testing.T) {
	repo := &positionStoreRepo{}
	ctx := context.Background()
	ex := newExitExchange()
	ex.placeErr = exchange.ErrOrderStateUnknown
	first := storeService(repo, ex)
	first.gridStep(ctx, testGrid, newGridBook(testGrid), 110, ex)
	id := ex.orders[0].id

	ex.status[id] = gridOrderReport{state: gridOrderFilled, executedQty: 1, avgPrice: 110}
	svc, book := resumeGrid(t, repo, ex)
	if book.pending == nil || book.pending.clientOrderID != id {
		t.Fatalf("pending %+v", book.pending)
	}
	svc.gridStep(ctx, testGrid, book, 130, ex)
	if book.position != 1 || len(ex.orders) != 1 || len(repo.orders) != 0 {
		t.Fatalf("position=%v orders=%v records=%v", book.position, ex.orders, repo.orders)
	}
}

// The latched exit and its open sell come back too: nothing is sold twice.
func TestAnExitInFlightAtTheRestartIsNotSentAgain(t *testing.T) {
	repo := &positionStoreRepo{}
	ctx := context.Background()
	ex := newExitExchange()
	first := storeService(repo, ex)
	book := newGridBook(testGrid)
	book.rule = stopAt(10)
	first.gridStep(ctx, testGrid, book, 110, ex)
	ex.leaveNew = true
	first.gridStep(ctx, testGrid, book, 90, ex)
	id := ex.sells()[0].id

	svc, resumed := resumeGrid(t, repo, ex)
	if resumed.exiting != model.ExitStopLoss || resumed.pending == nil || !resumed.pending.exit {
		t.Fatalf("resumed %+v", resumed)
	}
	ex.status[id] = gridOrderReport{state: gridOrderFilled, executedQty: 1, avgPrice: 90}
	svc.gridStep(ctx, testGrid, resumed, 90, ex)
	if len(ex.sells()) != 1 || resumed.position != 0 {
		t.Fatalf("sells=%v position=%v", ex.sells(), resumed.position)
	}
}

// The exchange had the sell and does not find it now: more of it may have filled
// than was stored, so the stop must not sell the rest by that.
func TestAnUnfindableKnownOrderIsNotGuessed(t *testing.T) {
	ex := newExitExchange()
	ex.status["x"] = gridOrderReport{state: gridOrderNotFound}
	svc := storeService(&positionStoreRepo{}, ex)
	order := &gridPendingOrder{clientOrderID: "x", side: "SELL", quantity: 1, executedQty: 0.4, cancelUnsure: true, provider: "binance"}
	states := map[stateKey]storedState{{model.BotModeGrid, testGrid.symbol}: {Quantity: 1, Cost: 100, Exiting: model.ExitStopLoss, Pending: storeOrder(order)}}
	if _, _, _, err := svc.splitStates(context.Background(), states, model.BotModeGrid, testGrid.symbol, nil); !errors.Is(err, input.ErrOrderUnread) {
		t.Fatalf("err = %v", err)
	}
	// Nor in the run, however long it is missing.
	book := newGridBook(testGrid)
	now := time.Now()
	book.now = func() time.Time { return now }
	book.position, book.cost, book.provider, book.exiting, book.pending = 1, 100, "binance", model.ExitStopLoss, order
	for i := 0; i < 5; i++ {
		now = now.Add(gridUnknownGrace)
		svc.gridStep(context.Background(), testGrid, book, 80, ex)
	}
	if len(ex.sells()) != 0 || book.pending != order {
		t.Fatalf("sells=%v pending=%v", ex.sells(), book.pending)
	}
}

// Coins bought on Bitkub, in this run or before a restart, are not sold with the keys of an
// account that does not have the buy.
func TestBitkubCoinsNeedTheirAccount(t *testing.T) {
	ex := newExitExchange()
	ex.keys, ex.lookupErr = "newnew", exchange.ErrOtherKeys
	svc := storeService(&positionStoreRepo{}, ex)
	proof := storedState{ProofID: "sig-r-1-oldold", ProofKeys: "oldold"}.proof()
	if svc.confirmAccount(context.Background(), "BTCTHB", "bitkub", &proof, ex) {
		t.Fatal("another account was taken for the one that holds the coins")
	}
	order := &gridPendingOrder{clientOrderID: "sig-r-2", side: "SELL", quantity: 1, provider: "bitkub"}
	bought := proofOf(&gridPendingOrder{clientOrderID: "sig-r-1-oldold", provider: "bitkub"})
	if svc.useAccount(context.Background(), "BTCTHB", order, &bought, ex) {
		t.Fatal("coins of this run may be sold from another account")
	}
	ex.keys, ex.lookupErr = "oldold", nil
	if !svc.useAccount(context.Background(), "BTCTHB", order, &bought, ex) {
		t.Fatal("the keys of the buy were refused")
	}
}

func TestAutoPositionSurvivesARestart(t *testing.T) {
	repo := &positionStoreRepo{}
	ctx := context.Background()
	ex := newExitExchange()
	ex.placeResp.provider = "binance"
	first := storeService(repo, ex)
	first.botMode = model.BotModeAuto
	first.signalTradeStep(ctx, newSignalOrderBook(), "BTCUSDT", "BUY", 1, 100, ex)
	if first.positions["BTCUSDT"] == nil || len(repo.orders) != 0 {
		t.Fatalf("positions=%v records=%v", first.positions, repo.orders)
	}

	svc := storeService(repo, ex)
	states, err := svc.loadStates(ctx)
	if err != nil {
		t.Fatal(err)
	}
	mine, others, _, err := svc.splitStates(ctx, states, model.BotModeAuto, "", nil)
	if err != nil {
		t.Fatal(err)
	}
	pos := mine["BTCUSDT"].position()
	if len(others) != 0 || pos.quantity != 1 || pos.entryPrice != 100 || pos.provider != "binance" {
		t.Fatalf("others=%v pos=%+v", others, pos)
	}
}

// Without a stored position a crash would lose the coins: nothing is bought.
func TestNothingIsBoughtThatCannotBeStored(t *testing.T) {
	repo := &positionStoreRepo{saveErr: errors.New("down")}
	ex := newExitExchange()
	svc := storeService(repo, ex)
	book := newGridBook(testGrid)
	svc.gridStep(context.Background(), testGrid, book, 110, ex)
	if len(ex.orders) != 0 || book.pending != nil || len(repo.orders) != 0 {
		t.Fatalf("orders=%v pending=%v records=%v", ex.orders, book.pending, repo.orders)
	}
}

// Another bot does not silently leave the coins of the earlier one alone.
func TestStartNamesCoinsItWouldNotWatch(t *testing.T) {
	repo := &positionStoreRepo{}
	ex := newExitExchange()
	storeService(repo, ex).gridStep(context.Background(), testGrid, newGridBook(testGrid), 110, ex)

	svc := storeService(repo, ex)
	var left *input.OrdersLeftError
	if err := svc.Start(context.Background(), &input.BotStartParams{BotMode: "SIGNAL"}); !errors.As(err, &left) {
		t.Fatalf("start = %v", err)
	}
	if len(left.Orders) != 1 || !strings.Contains(left.Orders[0].ClientOrderID, testGrid.symbol) || len(repo.rows) != 1 {
		t.Fatalf("left=%+v rows=%v", left.Orders, repo.rows)
	}
	if err := svc.Start(context.Background(), &input.BotStartParams{BotMode: "SIGNAL", CheckedOrders: []string{left.Orders[0].ClientOrderID}}); err != nil {
		t.Fatal(err)
	}
	defer func() { _ = svc.Stop(context.Background()) }()
	if len(repo.rows) != 0 {
		t.Fatalf("rows=%v", repo.rows)
	}
}

// A row that could not be removed must not come back as a position.
func TestAPositionThatCouldNotBeRemovedIsRemovedBeforeTheNextStart(t *testing.T) {
	repo := &positionStoreRepo{}
	ctx := context.Background()
	ex := newExitExchange()
	svc := storeService(repo, ex)
	svc.gridStep(ctx, testGrid, newGridBook(testGrid), 110, ex)
	repo.dropErr = errors.New("down")
	_ = svc.dropState(model.BotModeGrid, testGrid.symbol)
	if _, err := svc.loadStates(ctx); err == nil {
		t.Fatal("read a row that should be gone")
	}
	repo.dropErr = nil
	if states, err := svc.loadStates(ctx); err != nil || len(states) != 0 {
		t.Fatalf("states=%v err=%v", states, err)
	}
}

func TestAnOrderOnceSeenIsNotConfirmedAwayWhileTheExchangeIsDown(t *testing.T) {
	repo := &unresolvedStoreRepo{}
	svc := NewBotService(repo, &MockRedisPublisher{}, &MockWebSocketBroadcaster{})
	ex := newExitExchange()
	ex.keys, ex.lookupErr = "k1", errors.New("down")
	svc.orderLookup = func(string) gridExchange { return ex }
	order := unknownOrder("b", time.Hour)
	order.cancelUnsure = true
	svc.parkUnknownOrders("BTCUSDT", order)
	params := &input.BotStartParams{BotMode: "SIGNAL", CheckedOrders: []string{"b"}}
	if err := svc.Start(context.Background(), params); !errors.Is(err, input.ErrOrderUnread) {
		t.Fatalf("start = %v", err)
	}
}

// A run that crashed while cancelling: the exchange cannot be asked, so the
// known part of the fill is not taken for all of it.
func TestStartWaitsWhileACancelledOrderCannotBeRead(t *testing.T) {
	repo := &positionStoreRepo{}
	ex := newExitExchange()
	svc := storeService(repo, ex)
	order := &gridPendingOrder{clientOrderID: "x", side: "SELL", price: 130, quantity: 1, executedQty: 0.4, submittedAt: time.Now().Add(-time.Hour), cancelUnsure: true, provider: "binance_th"}
	book := newGridBook(testGrid)
	book.position, book.cost, book.provider = 1, 100, "binance_th"
	if err := svc.saveGrid(testGrid.symbol, book, order); err != nil {
		t.Fatal(err)
	}
	ex.keys, ex.lookupErr = "k1", errors.New("down")
	restarted := storeService(repo, ex)
	params := &input.BotStartParams{Symbol: testGrid.symbol, Quantity: 1, GridLevels: testGrid.gridLevels, LowerPrice: testGrid.lowerPrice, UpperPrice: testGrid.upperPrice, CheckedOrders: []string{"x"}}
	if err := restarted.Start(context.Background(), params); !errors.Is(err, input.ErrOrderUnread) || len(repo.rows) != 1 {
		t.Fatalf("start = %v rows=%v", err, repo.rows)
	}
}

func TestStopFailsWhileItsCoinsWouldComeBack(t *testing.T) {
	repo := &positionStoreRepo{}
	ex := newExitExchange()
	svc := storeService(repo, ex)
	svc.gridStep(context.Background(), testGrid, newGridBook(testGrid), 110, ex)
	repo.dropErr = errors.New("down")
	_ = svc.dropState(model.BotModeGrid, testGrid.symbol)
	if err := svc.Stop(context.Background()); err == nil || errors.Is(err, input.ErrBotNotRunning) {
		t.Fatalf("stop = %v", err)
	}
	repo.dropErr = nil
	if err := svc.Stop(context.Background()); !errors.Is(err, input.ErrBotNotRunning) || len(repo.rows) != 0 {
		t.Fatalf("stop = %v rows=%v", err, repo.rows)
	}
}

type deadSubscriber struct{ MockRedisPublisher }

func (*deadSubscriber) SubscribeOrderSignals(context.Context) (<-chan *output.OrderSignal, error) {
	return nil, errors.New("redis down")
}

// What Auto holds is watched without signals too.
func TestAutoGoesOnWithoutSignals(t *testing.T) {
	svc := NewBotService(&positionStoreRepo{}, &deadSubscriber{}, &MockWebSocketBroadcaster{})
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan struct{})
	go func() { svc.autoTradingLoop(ctx, input.SignalConfig{}, nil); close(done) }()
	select {
	case <-done:
		t.Fatal("the loop gave up")
	case <-time.After(50 * time.Millisecond):
	}
	cancel()
	<-done
}

// A stop after a crash lets go of the coins, also when no loop runs.
func TestAStopAfterACrashLetsGo(t *testing.T) {
	repo := &positionStoreRepo{rows: map[stateKey][]byte{
		{model.BotModeGrid, "BTCUSDT"}: []byte(`{"quantity":1,"cost":100,"exiting":"STOP_LOSS"}`),
		{model.BotModeAuto, "ETHUSDT"}: []byte(`not json`),
	}}
	svc := storeService(repo, newExitExchange())
	if err := svc.Stop(context.Background()); !errors.Is(err, input.ErrBotNotRunning) || len(repo.rows) != 0 {
		t.Fatalf("stop = %v rows=%v", err, repo.rows)
	}
}

// With the keys of another account the fill of a cancelled order is not known.
func TestStartWaitsForTheKeysOfACancelledOrder(t *testing.T) {
	ex := newExitExchange()
	ex.lookupErr = exchange.ErrOtherKeys
	svc := storeService(&positionStoreRepo{}, ex)
	order := &gridPendingOrder{clientOrderID: "x", side: "SELL", price: 130, quantity: 1, executedQty: 0.3, submittedAt: time.Now().Add(-time.Hour), cancelUnsure: true, provider: "binance_th"}
	states := map[stateKey]storedState{{model.BotModeGrid, testGrid.symbol}: {Quantity: 1, Cost: 100, Pending: storeOrder(order)}}
	if _, _, _, err := svc.splitStates(context.Background(), states, model.BotModeGrid, testGrid.symbol, nil); !errors.Is(err, input.ErrOrderUnread) {
		t.Fatalf("err = %v", err)
	}
}

// After a stop-loss the grid buys nothing, also after a restart.
func TestAGridStoppedByARuleStaysStoppedAfterARestart(t *testing.T) {
	repo := &positionStoreRepo{}
	svc := storeService(repo, newExitExchange())
	book := newGridBook(testGrid)
	book.exiting = model.ExitStopLoss // just sold
	if err := svc.saveGrid(testGrid.symbol, book, nil); err != nil {
		t.Fatal(err)
	}
	ex := newExitExchange()
	restarted, again := resumeGrid(t, repo, ex)
	if side := restarted.gridStep(context.Background(), testGrid, again, 110, ex); side != "" || again.stoppedBy != model.ExitStopLoss || again.pending != nil {
		t.Fatalf("side=%q book=%+v", side, again)
	}
}

type ownerRules struct {
	repository.StopLossTakeProfitRepository
	owner string
}

func (r ownerRules) Get(_ context.Context, owner, _ string) (*model.StopLossTakeProfit, error) {
	if owner != r.owner {
		return nil, nil
	}
	rule := stopAt(10)
	return &rule, nil
}

// Started again by a user without a rule, the coins keep the rule they had.
func TestResumedCoinsKeepTheirRule(t *testing.T) {
	svc := storeService(&positionStoreRepo{}, newExitExchange())
	svc.exitRules, svc.runOwner = ownerRules{owner: "a"}, "b"
	svc.heldOwners = map[string]string{"BTCUSDT": "a"}
	if rule, err := svc.loadExitRule(context.Background(), "BTCUSDT"); err != nil || rule != stopAt(10) {
		t.Fatalf("rule=%+v err=%v", rule, err)
	}
	if err := svc.saveState(model.BotModeGrid, "BTCUSDT", storedState{}); err != nil {
		t.Fatal(err)
	}
	if rule, _ := svc.loadExitRule(context.Background(), "BTCUSDT"); rule == stopAt(10) {
		t.Fatal("the rule of another user outlives the coins")
	}
}

// The stop that cancels a buy is stored before the cancel goes out.
func TestAStopIsStoredBeforeItsCancel(t *testing.T) {
	repo := &positionStoreRepo{}
	svc := storeService(repo, newExitExchange())
	book := newGridBook(testGrid)
	book.exiting = model.ExitStopLoss
	order := &gridPendingOrder{clientOrderID: "b", side: "BUY", quantity: 1, price: 100, executedQty: 0.4, submittedAt: time.Now(), cancelNow: true, provider: "binance"}
	book.pending = order
	stored := ""
	ex := &cancelHook{exitExchange: newExitExchange(), before: func() { stored = string(repo.rows[stateKey{model.BotModeGrid, testGrid.symbol}]) }}
	svc.cancelStaleGridOrder(context.Background(), testGrid, book, order, ex)
	if !strings.Contains(stored, model.ExitStopLoss) {
		t.Fatalf("stored before the cancel: %q", stored)
	}
}

type cancelHook struct {
	*exitExchange
	before func()
}

func (c *cancelHook) cancel(ctx context.Context, provider, id string, since time.Time) error {
	c.before()
	return c.exitExchange.cancel(ctx, provider, id, since)
}

// No keys of the exchange at all: the fill of the cancelled order is not known.
func TestStartWaitsWithoutTheKeysOfTheExchange(t *testing.T) {
	ex := newExitExchange()
	ex.lookupErr = exchange.ErrReconcileUnsupported
	svc := storeService(&positionStoreRepo{}, ex)
	order := &gridPendingOrder{clientOrderID: "x", side: "SELL", quantity: 1, executedQty: 0.3, cancelUnsure: true, provider: "binance_th"}
	states := map[stateKey]storedState{{model.BotModeGrid, testGrid.symbol}: {Quantity: 1, Cost: 100, Pending: storeOrder(order)}}
	if _, _, _, err := svc.splitStates(context.Background(), states, model.BotModeGrid, testGrid.symbol, nil); !errors.Is(err, input.ErrOrderUnread) {
		t.Fatalf("err = %v", err)
	}
}

type hangingSubscriber struct{ MockRedisPublisher }

func (*hangingSubscriber) SubscribeOrderSignals(ctx context.Context) (<-chan *output.OrderSignal, error) {
	select {} // a server that never answers
}

func TestAutoDoesNotWaitForTheSubscription(t *testing.T) {
	svc := NewBotService(&positionStoreRepo{}, &hangingSubscriber{}, &MockWebSocketBroadcaster{})
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan struct{})
	go func() { svc.autoTradingLoop(ctx, input.SignalConfig{}, nil); close(done) }()
	cancel()
	select {
	case <-done:
	case <-time.After(2 * time.Second):
		t.Fatal("the loop hangs with the subscription")
	}
}

// The stop cannot be stored: a crash after its cancel would forget it.
func TestNoCancelWithoutItsStopStored(t *testing.T) {
	repo := &positionStoreRepo{saveErr: errors.New("down")}
	svc := storeService(repo, newExitExchange())
	book := newGridBook(testGrid)
	book.exiting = model.ExitStopLoss
	order := &gridPendingOrder{clientOrderID: "b", side: "BUY", quantity: 1, price: 100, executedQty: 0.4, submittedAt: time.Now(), cancelNow: true, provider: "binance"}
	ex := newExitExchange()
	svc.cancelStaleGridOrder(context.Background(), testGrid, book, order, ex)
	if len(ex.cancels) != 0 {
		t.Fatal("cancelled without storing the stop")
	}
	// Not for ever with a buy, which adds to the position.
	for _, side := range []string{"BUY", "SELL"} {
		late, open := newExitExchange(), *order
		open.side, open.unstoredSince = side, time.Now().Add(-time.Minute)
		svc.cancelStaleGridOrder(context.Background(), testGrid, book, &open, late)
		if (len(late.cancels) == 1) != (side == "BUY") {
			t.Fatalf("%s: cancels=%v", side, late.cancels)
		}
	}
	repo.saveErr = nil
	svc.cancelStaleGridOrder(context.Background(), testGrid, book, order, ex)
	if len(ex.cancels) != 1 {
		t.Fatal("not cancelled at once when the stop is stored")
	}
}

// One order that cannot be read holds back its own symbol only.
func TestAutoProtectsTheOthersWhileOneOrderCannotBeRead(t *testing.T) {
	ex := newExitExchange()
	ex.lookupErr = exchange.ErrReconcileUnsupported
	svc := storeService(&positionStoreRepo{}, ex)
	order := &gridPendingOrder{clientOrderID: "x", side: "SELL", quantity: 1, executedQty: 0.3, cancelUnsure: true, provider: "binance_th"}
	states := map[stateKey]storedState{
		{model.BotModeAuto, "SOLTHB"}:  {Quantity: 1, Cost: 100, Pending: storeOrder(order)},
		{model.BotModeAuto, "BTCUSDT"}: {Quantity: 1, Cost: 100},
	}
	mine, _, follow, err := svc.splitStates(context.Background(), states, model.BotModeAuto, "", nil)
	if err != nil || len(mine) != 2 || mine["SOLTHB"].Pending == nil || !follow["x"] {
		t.Fatalf("mine=%+v follow=%v err=%v", mine, follow, err)
	}
}

// The status tells the strategy bots which coins of the account are the bot's.
func TestStatusListsTheCoinsTheBotHolds(t *testing.T) {
	repo := &positionStoreRepo{}
	svc := NewBotService(repo, &MockRedisPublisher{}, &MockWebSocketBroadcaster{})
	for symbol, st := range map[string]storedState{
		"BTCTHB": {Quantity: 1, Fees: 0.1, Provider: "binance_th", Pending: &storedOrder{Side: "BUY", Quantity: 0.5, ExecutedQty: 0.1}},
		"ETHTHB": {Quantity: 1, Provider: "binance_th", Pending: &storedOrder{Side: "SELL", Quantity: 0.75, ExecutedQty: 0.25}},
		"SOLTHB": {Pending: &storedOrder{Side: "BUY", Quantity: 2, Provider: "binance_th"}},
		"BNBTHB": {Quantity: 1, Provider: "binance_th", Pending: &storedOrder{Side: "SELL", Quantity: 1, Unknown: true}},
		"ADATHB": {Quantity: 1, Provider: "binance_th", Pending: &storedOrder{Side: "SELL", Quantity: 1, CancelUnsure: true}},
	} {
		if err := svc.saveState(model.BotModeAuto, symbol, st); err != nil {
			t.Fatal(err)
		}
	}
	status, err := svc.GetStatus(context.Background())
	if err != nil || status.HeldUnknown {
		t.Fatalf("status=%+v err=%v", status, err)
	}
	got := map[string]model.HeldCoins{}
	for _, h := range status.HeldCoins {
		got[h.Symbol] = h
	}
	if want := map[string]model.HeldCoins{
		"BTCTHB": {Symbol: "BTCTHB", Exchange: "binance_th", Quantity: 1, Buying: 0.4},
		"ETHTHB": {Symbol: "ETHTHB", Exchange: "binance_th", Quantity: 0.75, Selling: 0.5},
		"SOLTHB": {Symbol: "SOLTHB", Exchange: "binance_th", Buying: 2},
		"BNBTHB": {Symbol: "BNBTHB", Exchange: "binance_th", Quantity: 1},
		"ADATHB": {Symbol: "ADATHB", Exchange: "binance_th", Quantity: 1},
	}; !maps.Equal(got, want) {
		t.Fatalf("got %v, want %v", got, want)
	}
}
