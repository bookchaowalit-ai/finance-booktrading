package service

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"slices"
	"strings"
	"time"

	"trading-bot-system/backend/internal/adapter/exchange"
	"trading-bot-system/backend/internal/domain/model"
	"trading-bot-system/backend/internal/domain/repository"
	"trading-bot-system/backend/internal/logger"
	"trading-bot-system/backend/internal/port/input"
)

// What a grid or auto run holds is stored on every change, so that the next
// start of the same bot goes on protecting it after a crash or a deploy. A stop
// by the user drops it: from then on the coins are the user's to look after.

// storedOrder is a gridPendingOrder as it is stored.
type storedOrder struct {
	ClientOrderID string    `json:"id"`
	Side          string    `json:"side"`
	Level         int       `json:"level,omitempty"`
	Quantity      float64   `json:"quantity"`
	Price         float64   `json:"price"`
	SubmittedAt   time.Time `json:"submitted_at"`
	Provider      string    `json:"provider,omitempty"`
	Unknown       bool      `json:"unknown,omitempty"`
	CancelUnsure  bool      `json:"cancel_unsure,omitempty"`
	Exit          bool      `json:"exit,omitempty"`
	Dust          float64   `json:"dust,omitempty"`
	ExecutedQty   float64   `json:"executed_qty,omitempty"`
	AvgPrice      float64   `json:"avg_price,omitempty"`
	AvgQty        float64   `json:"avg_qty,omitempty"`
	BaseFee       float64   `json:"base_fee,omitempty"`
	StopReason    string    `json:"stop_reason,omitempty"`
	Peak          float64   `json:"peak,omitempty"`
	Ref           string    `json:"ref,omitempty"` // see exchange.OrderRef
}

// storedState is what a run holds of one symbol.
type storedState struct {
	Quantity    float64      `json:"quantity"`
	Cost        float64      `json:"cost"`
	Fees        float64      `json:"fees,omitempty"`
	Peak        float64      `json:"peak,omitempty"`
	Provider    string       `json:"provider,omitempty"`
	ProofID     string       `json:"proof_id,omitempty"`
	ProofAt     time.Time    `json:"proof_at"`
	ProofKeys   string       `json:"proof_keys,omitempty"`
	ProofRef    string       `json:"proof_ref,omitempty"`
	ProofAcct   string       `json:"proof_account,omitempty"` // see buyProof.ref
	BoughtAt    time.Time    `json:"bought_at"`
	Exiting     string       `json:"exiting,omitempty"`
	Levels      []int        `json:"levels,omitempty"`
	SafetyCount int          `json:"safety_count,omitempty"`
	EntryTime   time.Time    `json:"entry_time"`
	Pending     *storedOrder `json:"pending,omitempty"`
	StoppedBy   string       `json:"stopped_by,omitempty"` // a grid that buys nothing until the user stops it
	Owner       string       `json:"owner,omitempty"`      // whose saved rule protects it
}

// holds reports whether there are coins, or an order that may bring some.
func (st storedState) holds() bool { return st.Quantity > positionEpsilon || st.Pending != nil }

func (st storedState) empty() bool { return !st.holds() && st.StoppedBy == "" }

func storeOrder(o *gridPendingOrder) *storedOrder {
	if o == nil {
		return nil
	}
	return &storedOrder{o.clientOrderID, o.side, o.level, o.quantity, o.price, o.submittedAt.UTC(), o.provider, o.unknown,
		o.cancelUnsure, o.exit, o.dust, o.executedQty, o.avgPrice, o.avgQty, o.baseFee, o.stopReason, o.peak, ""}
}

func (o *storedOrder) pending() *gridPendingOrder {
	if o == nil {
		return nil
	}
	return &gridPendingOrder{clientOrderID: o.ClientOrderID, side: o.Side, level: o.Level, quantity: o.Quantity, price: o.Price,
		submittedAt: o.SubmittedAt, provider: o.Provider, unknown: o.Unknown, cancelUnsure: o.CancelUnsure, exit: o.Exit, dust: o.Dust,
		executedQty: o.ExecutedQty, avgPrice: o.AvgPrice, avgQty: o.AvgQty, baseFee: o.BaseFee,
		stopReason: o.StopReason, peak: o.Peak}
}

// state is what the book holds, with pending as its open order.
func (b *gridBook) state(pending *gridPendingOrder) storedState {
	st := storedState{Quantity: b.position, Cost: b.cost, Fees: b.fees, Peak: b.peak, Provider: b.provider, ProofID: b.proof.clientOrderID,
		ProofAt: b.proof.submittedAt.UTC(), ProofKeys: b.proof.account, ProofAcct: b.proof.ref, BoughtAt: b.boughtAt.UTC(), Exiting: b.exiting, Pending: storeOrder(pending), StoppedBy: b.stoppedBy}
	if b.position <= positionEpsilon && st.StoppedBy == "" {
		st.StoppedBy = stopLatch(b.exiting) // the next tick sets it in the book
	}
	for level := range b.heldLevels {
		st.Levels = append(st.Levels, level)
	}
	slices.Sort(st.Levels)
	return st
}

// stopLatch is what keeps a grid from buying after an exit for reason.
func stopLatch(reason string) string {
	if reason == model.ExitTakeProfit {
		return ""
	}
	return reason
}

// resume puts what an earlier run held into a new book.
func (b *gridBook) resume(st storedState, gridLevels int) {
	b.position, b.cost, b.fees, b.peak, b.provider = st.Quantity, st.Cost, st.Fees, st.Peak, st.Provider
	b.proof, b.boughtAt, b.exiting = st.proof(), st.BoughtAt, st.Exiting
	b.stoppedBy = st.StoppedBy
	for _, level := range st.Levels {
		b.heldLevels[min(level, gridLevels-1)] = true
	}
	b.pending = st.Pending.pending()
}

func (pos *positionInfo) state() storedState {
	return storedState{Quantity: pos.quantity, Cost: pos.entryPrice * pos.quantity, Fees: pos.fees, Peak: pos.peakPrice, Provider: pos.provider,
		ProofID: pos.proof.clientOrderID, ProofAt: pos.proof.submittedAt.UTC(), ProofKeys: pos.proof.account, ProofAcct: pos.proof.ref, BoughtAt: pos.boughtAt.UTC(),
		Exiting: pos.exiting, SafetyCount: pos.safetyCount, EntryTime: pos.entryTime.UTC()}
}

func (st storedState) proof() buyProof {
	return buyProof{st.ProofID, st.ProofAt, st.ProofKeys, st.ProofAcct}
}

func (st storedState) position() *positionInfo {
	return &positionInfo{entryPrice: st.Cost / st.Quantity, quantity: st.Quantity, fees: st.Fees, peakPrice: st.Peak, provider: st.Provider,
		proof: st.proof(), boughtAt: st.BoughtAt, exiting: st.Exiting, safetyCount: st.SafetyCount, entryTime: st.EntryTime}
}

type stateKey struct {
	mode   model.BotMode
	symbol string
}

// saveState stores what a run holds of a symbol, when it changed.
func (s *BotServiceImpl) saveState(mode model.BotMode, symbol string, st storedState) error {
	store, ok := s.botStatusRepo.(repository.PositionStore)
	if !ok {
		return nil
	}
	s.runningMu.Lock()
	if !st.holds() {
		delete(s.heldOwners, symbol) // sold: what is bought next is the run's own
	}
	if st.Owner = s.heldOwners[symbol]; st.Owner == "" {
		st.Owner = s.runOwner
	}
	s.runningMu.Unlock()
	if st.empty() {
		return s.dropState(mode, symbol)
	}
	st.ProofRef = exchange.OrderRef(symbol, st.ProofID)
	if st.Pending != nil {
		st.Pending.Ref = exchange.OrderRef(symbol, st.Pending.ClientOrderID)
	}
	data, err := json.Marshal(st)
	if err != nil {
		return err
	}
	s.stateMu.Lock()
	defer s.stateMu.Unlock()
	key := stateKey{mode, symbol}
	if bytes.Equal(s.savedStates[key], data) {
		return nil
	}
	ctx, cancel := context.WithTimeout(context.Background(), tradedSymbolPersistTimeout)
	defer cancel()
	if err := store.SavePosition(ctx, string(mode), symbol, data); err != nil {
		logger.Error("Position not stored: a restart now would lose it", "symbol", symbol, "error", err)
		return fmt.Errorf("position not stored: %v", err) // %v: not an unknown exchange outcome
	}
	delete(s.staleStates, key)
	s.savedStates[key] = data
	return nil
}

// dropState removes what is stored of a symbol. When that fails, the next start
// tries again before it reads anything.
func (s *BotServiceImpl) dropState(mode model.BotMode, symbol string) error {
	store, ok := s.botStatusRepo.(repository.PositionStore)
	if !ok {
		return nil
	}
	s.stateMu.Lock()
	defer s.stateMu.Unlock()
	key := stateKey{mode, symbol}
	if s.savedStates[key] == nil && !s.staleStates[key] {
		return nil
	}
	ctx, cancel := context.WithTimeout(context.Background(), tradedSymbolPersistTimeout)
	defer cancel()
	if err := store.DeletePosition(ctx, string(mode), symbol); err != nil {
		s.staleStates[key] = true
		logger.Error("Stored position not removed", "symbol", symbol, "error", err)
		return fmt.Errorf("stored position not removed: %v", err)
	}
	delete(s.savedStates, key)
	delete(s.staleStates, key)
	return nil
}

func (s *BotServiceImpl) saveGrid(symbol string, book *gridBook, pending *gridPendingOrder) error {
	return s.saveState(model.BotModeGrid, symbol, book.state(pending))
}

// saveAuto stores one auto position with its open order; other modes hold none.
func (s *BotServiceImpl) saveAuto(symbol string, pending *gridPendingOrder) error {
	st := storedState{}
	s.runningMu.RLock()
	auto := s.botMode == model.BotModeAuto
	if pos := s.positions[symbol]; pos != nil {
		st = pos.state()
	}
	s.runningMu.RUnlock()
	if !auto {
		return nil
	}
	st.Pending = storeOrder(pending)
	return s.saveState(model.BotModeAuto, symbol, st)
}

// saveAllAuto stores every auto position that changed. A failure is logged and
// made up for on the next tick.
func (s *BotServiceImpl) saveAllAuto(orders *signalOrderBook) {
	symbols := map[string]bool{}
	for symbol := range orders.pending {
		symbols[symbol] = true
	}
	s.runningMu.RLock()
	for symbol := range s.positions {
		symbols[symbol] = true
	}
	s.runningMu.RUnlock()
	for _, symbol := range s.savedSymbols(model.BotModeAuto) {
		symbols[symbol] = true
	}
	for symbol := range symbols {
		_ = s.saveAuto(symbol, orders.pending[symbol])
	}
}

func (s *BotServiceImpl) savedSymbols(mode model.BotMode) (out []string) {
	s.stateMu.Lock()
	defer s.stateMu.Unlock()
	for key := range s.savedStates {
		if key.mode == mode {
			out = append(out, key.symbol)
		}
	}
	return out
}

// dropStale removes the rows that could not be removed when they should have been.
func (s *BotServiceImpl) dropStale() error {
	s.stateMu.Lock()
	stale := make([]stateKey, 0, len(s.staleStates))
	for key := range s.staleStates {
		stale = append(stale, key)
	}
	s.stateMu.Unlock()
	for _, key := range stale {
		if err := s.dropState(key.mode, key.symbol); err != nil {
			return err
		}
	}
	return nil
}

// dropAllStates lets go of everything stored, also of rows that cannot be read:
// the user stopped the bot, so the coins are theirs to look after.
func (s *BotServiceImpl) dropAllStates(ctx context.Context) error {
	store, ok := s.botStatusRepo.(repository.PositionStore)
	if !ok {
		return nil
	}
	ctx, cancel := context.WithTimeout(ctx, tradedSymbolPersistTimeout)
	defer cancel()
	rows, err := store.ListPositions(ctx)
	if err != nil {
		return fmt.Errorf("what the previous run held cannot be read, so it is not let go of: %w", err)
	}
	s.stateMu.Lock()
	for _, row := range rows {
		s.staleStates[stateKey{model.BotMode(row.Mode), row.Symbol}] = true
	}
	s.stateMu.Unlock()
	if err := s.dropStale(); err != nil {
		return err
	}
	for _, row := range rows {
		var st storedState
		if json.Unmarshal(row.State, &st) == nil {
			s.reportUnwatched(row.Symbol, st.Quantity)
		}
	}
	return nil
}

// loadStates reads what earlier runs held.
func (s *BotServiceImpl) loadStates(ctx context.Context) (map[stateKey]storedState, error) {
	store, ok := s.botStatusRepo.(repository.PositionStore)
	if !ok {
		return nil, nil
	}
	if err := s.dropStale(); err != nil {
		return nil, err
	}
	ctx, cancel := context.WithTimeout(ctx, tradedSymbolPersistTimeout)
	defer cancel()
	rows, err := store.ListPositions(ctx)
	if err != nil {
		return nil, fmt.Errorf("what the previous run held cannot be read: %w", err)
	}
	out := make(map[stateKey]storedState, len(rows))
	s.stateMu.Lock()
	defer s.stateMu.Unlock()
	for _, row := range rows {
		var st storedState
		if err := json.Unmarshal(row.State, &st); err != nil {
			return nil, fmt.Errorf("the stored position of %s cannot be read: %w", row.Symbol, err)
		}
		key := stateKey{model.BotMode(row.Mode), row.Symbol}
		if st.empty() {
			continue
		}
		exchange.RestoreOrderRef(row.Symbol, st.ProofID, st.ProofRef)
		if st.Pending != nil {
			exchange.RestoreOrderRef(row.Symbol, st.Pending.ClientOrderID, st.Pending.Ref)
			exchange.NoteSent(row.Symbol, st.Pending.ClientOrderID, st.Pending.Side, st.Pending.Quantity)
		}
		out[key] = st
		s.savedStates[key] = row.State
	}
	return out, nil
}

// heldCoins lists the coins the stored positions need on the account, with how
// many of them an open sell should have locked, and what an open buy may bring. A
// sell of unknown outcome, or one being cancelled, may have locked nothing.
func (s *BotServiceImpl) heldCoins(ctx context.Context) ([]model.HeldCoins, error) {
	store, ok := s.botStatusRepo.(repository.PositionStore)
	if !ok {
		return nil, nil
	}
	ctx, cancel := context.WithTimeout(ctx, tradedSymbolPersistTimeout)
	defer cancel()
	rows, err := store.ListPositions(ctx)
	if err != nil {
		return nil, err
	}
	var out []model.HeldCoins
	for _, row := range rows {
		var st storedState
		if err := json.Unmarshal(row.State, &st); err != nil {
			return nil, fmt.Errorf("the stored position of %s cannot be read: %w", row.Symbol, err)
		}
		held, buying, selling, provider := st.Quantity-st.Fees, 0.0, 0.0, st.Provider
		if o := st.Pending; o != nil {
			if o.Side == "BUY" {
				held += o.ExecutedQty
				buying = math.Max(0, o.Quantity-o.ExecutedQty)
			} else {
				held -= o.ExecutedQty
				if !o.Unknown && !o.CancelUnsure && !o.Exit {
					selling = math.Max(0, o.Quantity-o.ExecutedQty)
				}
			}
			if provider == "" {
				provider = o.Provider
			}
		}
		keys := st.ProofKeys
		if o := st.Pending; o != nil && keys == "" {
			keys = exchange.OrderAccount(o.ClientOrderID)
		}
		if held = math.Max(0, held); held+buying > positionEpsilon {
			out = append(out, model.HeldCoins{Symbol: row.Symbol, Exchange: provider, Keys: keys, Quantity: held, Buying: buying, Selling: math.Min(selling, held)})
		}
	}
	return out, nil
}

// unsureOrders are the open orders in states for which "not found" proves
// nothing: a cancel was asked for, or a Stop since has settled their record.
func (s *BotServiceImpl) unsureOrders(ctx context.Context, states map[stateKey]storedState) (map[string]bool, error) {
	records, err := s.unresolvedOrderList(ctx)
	if err != nil {
		return nil, err
	}
	unsure := map[string]bool{}
	for _, st := range states {
		if st.Pending != nil {
			unsure[st.Pending.ClientOrderID] = true
		}
	}
	for _, o := range records {
		unsure[o.ClientOrderID] = o.CancelUnsure
	}
	return unsure, nil
}

// splitStates divides what earlier runs held into what a run of mode on symbol
// goes on with and what it would not look after. Auto goes on with every symbol.
// follow holds the IDs of the open orders it goes on with. An order a cancel was
// asked for is only one of them while the exchange still finds it: Binance TH
// gives a cancelled order another ID. If not, and the exchange never confirmed it,
// it stays an order that the user has to check.
func (s *BotServiceImpl) splitStates(ctx context.Context, states map[stateKey]storedState, mode model.BotMode, symbol string, unsure map[string]bool) (mine map[string]storedState, others []stateKey, follow map[string]bool, err error) {
	mine, follow = map[string]storedState{}, map[string]bool{}
	for key, st := range states {
		if key.mode != mode || mode == model.BotModeGrid && key.symbol != symbol {
			if st.holds() {
				others = append(others, key)
			}
			continue
		}
		if o := st.Pending; o != nil {
			found := true
			if o.CancelUnsure || unsure[o.ClientOrderID] {
				if found, err = s.findable(ctx, key.symbol, st); err != nil && mode == model.BotModeAuto {
					// Only this symbol waits: the run asks again on every
					// tick, and the others need it to protect them.
					found, err = true, nil
				} else if err != nil {
					return nil, nil, nil, fmt.Errorf("%w: %s %s: %v", input.ErrOrderUnread, key.symbol, o.ClientOrderID, err)
				}
			}
			if found {
				follow[o.ClientOrderID] = true
			} else {
				st.Pending = nil
			}
		}
		if !st.empty() {
			mine[key.symbol] = st
		}
	}
	slices.SortFunc(others, func(a, b stateKey) int { return strings.Compare(a.leftID(), b.leftID()) })
	return mine, others, follow, nil
}

// findable reports whether the exchange has the order. An error means that this
// cannot be told now, also because the keys are not the order's, or because the
// exchange had it and does not find it: what it filled is then not known, and a
// guess could sell coins twice. The user puts the keys back, or stops the bot to
// let go of the coins.
func (s *BotServiceImpl) findable(ctx context.Context, symbol string, st storedState) (bool, error) {
	o := st.Pending.pending()
	ctx, cancel := context.WithTimeout(ctx, autoLookupTimeout)
	defer cancel()
	ex := s.lookupFor(symbol)
	report, err := ex.lookup(ctx, o.provider, o.clientOrderID, o.submittedAt)
	if noExitRules(o.provider) && (err == nil && o.seen() || errors.Is(err, exchange.ErrReconcileUnsupported)) {
		return true, nil // Bitkub forgets old orders: the run gives it its time
	}
	proof := st.proof()
	if errors.Is(err, exchange.ErrOtherKeys) && proof.clientOrderID != "" && s.confirmAccount(ctx, symbol, o.provider, &proof, ex) {
		report, err = sameAccountMiss(err) // new keys of the same account: they would find it
	}
	if err == nil && report.state == gridOrderNotFound && o.seen() {
		err = errNotFoundNow
	} else if unsureOrder(o, report, err) {
		return true, nil // the run asks the user
	}
	return err == nil && report.state != gridOrderNotFound, err
}

// otherAccount reports whether what st holds was bought, or its order sent, with
// other keys than those in use.
func (s *BotServiceImpl) otherAccount(st storedState) bool {
	return s.sentWithOtherKeys(st.Provider, st.ProofKeys) ||
		st.Pending != nil && s.sentWithOtherKeys(st.Pending.Provider, exchange.OrderAccount(st.Pending.ClientOrderID))
}

func (s *BotServiceImpl) sentWithOtherKeys(provider, account string) bool {
	return s.exchangeManager != nil && account != "" && account != s.exchangeManager.AccountTag(provider)
}

// leftID names a position in the list of things the user confirms.
func (k stateKey) leftID() string { return fmt.Sprintf("position:%s:%s", k.mode, k.symbol) }

// reportResumed tells the user what the run goes on with.
func (s *BotServiceImpl) reportResumed(symbol string, st storedState) {
	s.broadcaster.BroadcastBotActivity(&model.BotActivity{
		Timestamp: time.Now(),
		Activity:  "RESUMED",
		Symbol:    symbol,
		Message:   fmt.Sprintf("Going on with %.8f held before the restart; the exit rules watch it again", st.Quantity),
		Level:     "info",
	})
}

// uncheckable reports whether a lookup error leaves an order the exchange once
// had unjudged for now. Without its keys only the user can check it.
func uncheckable(ex gridExchange, o unresolvedOrder, err error) bool {
	return o.cancelUnsure && accountOf(ex, o.provider) != "" && !errors.Is(err, exchange.ErrOtherKeys) &&
		!errors.Is(err, exchange.ErrReconcileUnsupported) && !errors.Is(err, exchange.ErrMayBeRenamed)
}
