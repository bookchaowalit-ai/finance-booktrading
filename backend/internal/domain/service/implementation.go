package service

import (
	"context"
	"errors"
	"fmt"
	"math"
	"slices"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"

	"trading-bot-system/backend/internal/adapter/exchange"
	"trading-bot-system/backend/internal/adapter/exchange/bitkub"
	"trading-bot-system/backend/internal/config"
	"trading-bot-system/backend/internal/domain/model"
	"trading-bot-system/backend/internal/domain/repository"
	"trading-bot-system/backend/internal/logger"
	"trading-bot-system/backend/internal/port/input"
	"trading-bot-system/backend/internal/port/output"

	"github.com/google/uuid"
)

// OrderServiceImpl implements the OrderService interface
type OrderServiceImpl struct {
	orderRepo        repository.OrderRepository
	tradeHistoryRepo repository.TradeHistoryRepository
	orderExecutor    output.OrderExecutor
	broadcaster      output.WebSocketBroadcaster
	mu               sync.Mutex
}

// NewOrderService creates a new order service
func NewOrderService(
	orderRepo repository.OrderRepository,
	tradeHistoryRepo repository.TradeHistoryRepository,
	orderExecutor output.OrderExecutor,
	broadcaster output.WebSocketBroadcaster,
) input.OrderHandler {
	return &OrderServiceImpl{
		orderRepo:        orderRepo,
		tradeHistoryRepo: tradeHistoryRepo,
		orderExecutor:    orderExecutor,
		broadcaster:      broadcaster,
	}
}

// CreateOrder creates a new order
func (s *OrderServiceImpl) CreateOrder(ctx context.Context, req *model.OrderRequest) (*model.OrderResponse, error) {
	s.mu.Lock()
	defer s.mu.Unlock()

	order := &model.Order{
		ID:        uuid.New().String(),
		Symbol:    req.Symbol,
		Side:      req.Side,
		Type:      model.OrderTypeMarket,
		Quantity:  req.Quantity,
		Price:     req.Price,
		Status:    model.OrderStatusPending,
		CreatedAt: time.Now(),
		UpdatedAt: time.Now(),
	}

	// Save order to repository
	if err := s.orderRepo.Create(ctx, order); err != nil {
		return nil, fmt.Errorf("failed to create order: %w", err)
	}

	// Execute order on exchange
	executedOrder, err := s.orderExecutor.PlaceOrder(ctx, order)
	if err != nil {
		order.Status = model.OrderStatusRejected
		s.orderRepo.UpdateStatus(ctx, order.ID, model.OrderStatusRejected)
		return nil, fmt.Errorf("failed to execute order: %w", err)
	}

	// Update order status
	executedOrder.UpdatedAt = time.Now()
	if err := s.orderRepo.UpdateStatus(ctx, executedOrder.ID, executedOrder.Status); err != nil {
		logger.Info("Failed to update order status", "error", err)
	}

	// Create trade history if filled
	if executedOrder.Status == model.OrderStatusFilled {
		trade := &model.TradeHistory{
			ID:         uuid.New().String(),
			Symbol:     executedOrder.Symbol,
			Side:       executedOrder.Side,
			Quantity:   executedOrder.Quantity,
			Price:      executedOrder.Price,
			Total:      executedOrder.Quantity * executedOrder.Price,
			Fee:        executedOrder.Quantity * executedOrder.Price * 0.001, // 0.1% fee
			ExecutedAt: time.Now(),
		}
		s.tradeHistoryRepo.Add(ctx, trade)
	}

	// Broadcast order update
	s.broadcaster.BroadcastOrderUpdate(executedOrder)

	return &model.OrderResponse{
		OrderID:   executedOrder.ID,
		Symbol:    executedOrder.Symbol,
		Side:      executedOrder.Side,
		Quantity:  executedOrder.Quantity,
		Status:    executedOrder.Status,
		CreatedAt: executedOrder.CreatedAt,
	}, nil
}

// CancelOrder cancels an existing order
func (s *OrderServiceImpl) CancelOrder(ctx context.Context, orderID string) error {
	order, err := s.orderRepo.GetByID(ctx, orderID)
	if err != nil {
		return fmt.Errorf("failed to get order: %w", err)
	}

	if order.Status != model.OrderStatusPending {
		return fmt.Errorf("cannot cancel order with status %s", order.Status)
	}

	if err := s.orderExecutor.CancelOrder(ctx, orderID, order.Symbol); err != nil {
		return fmt.Errorf("failed to cancel order on exchange: %w", err)
	}

	if err := s.orderRepo.UpdateStatus(ctx, orderID, model.OrderStatusCancelled); err != nil {
		return fmt.Errorf("failed to update order status: %w", err)
	}

	// Broadcast order update
	s.broadcaster.BroadcastOrderUpdate(&model.Order{
		ID:     orderID,
		Status: model.OrderStatusCancelled,
	})

	return nil
}

// GetOrder retrieves an order by ID
func (s *OrderServiceImpl) GetOrder(ctx context.Context, orderID string) (*model.Order, error) {
	return s.orderRepo.GetByID(ctx, orderID)
}

// GetAllOrders retrieves all orders
func (s *OrderServiceImpl) GetAllOrders(ctx context.Context) ([]*model.Order, error) {
	return s.orderRepo.GetAll(ctx)
}

// GetOpenOrders retrieves all orders with PENDING status
func (s *OrderServiceImpl) GetOpenOrders(ctx context.Context) ([]*model.Order, error) {
	orders, err := s.orderRepo.GetAll(ctx)
	if err != nil {
		return nil, err
	}
	open := make([]*model.Order, 0)
	for _, o := range orders {
		if o.Status == model.OrderStatusPending {
			open = append(open, o)
		}
	}
	return open, nil
}

// MarketDataServiceImpl implements the MarketDataService interface
type MarketDataServiceImpl struct {
	exchangeStream output.ExchangeDataStream
	marketDataRepo repository.MarketDataRepository
	publisher      output.MarketDataPublisher
	broadcaster    output.WebSocketBroadcaster
	streaming      map[model.TradeSymbol]bool
	streamingMu    sync.RWMutex
	ctx            context.Context
	cancel         context.CancelFunc
}

// NewMarketDataService creates a new market data service
func NewMarketDataService(
	exchangeStream output.ExchangeDataStream,
	marketDataRepo repository.MarketDataRepository,
	publisher output.MarketDataPublisher,
	broadcaster output.WebSocketBroadcaster,
) input.MarketDataHandler {
	ctx, cancel := context.WithCancel(context.Background())
	return &MarketDataServiceImpl{
		exchangeStream: exchangeStream,
		marketDataRepo: marketDataRepo,
		publisher:      publisher,
		broadcaster:    broadcaster,
		streaming:      make(map[model.TradeSymbol]bool),
		ctx:            ctx,
		cancel:         cancel,
	}
}

// GetLatestPrice retrieves the latest price for a symbol
func (s *MarketDataServiceImpl) GetLatestPrice(ctx context.Context, symbol model.TradeSymbol) (*model.MarketData, error) {
	return s.marketDataRepo.GetLatest(ctx, symbol)
}

// GetPriceHistory retrieves price history for a symbol
func (s *MarketDataServiceImpl) GetPriceHistory(ctx context.Context, symbol model.TradeSymbol) ([]*model.MarketData, error) {
	return s.marketDataRepo.GetPriceHistory(ctx, symbol, 24*time.Hour)
}

// Subscribe subscribes to market data for a symbol
func (s *MarketDataServiceImpl) Subscribe(ctx context.Context, symbol model.TradeSymbol) (<-chan *model.MarketData, error) {
	// Simple implementation - return the exchange stream channel
	// In production, implement proper subscription management
	ch := make(chan *model.MarketData, 100)

	// Start forwarding messages
	go func() {
		streamCh := s.exchangeStream.GetStreamChannel()
		for {
			select {
			case <-ctx.Done():
				close(ch)
				return
			case data, ok := <-streamCh:
				if !ok {
					close(ch)
					return
				}
				if data.Symbol == symbol {
					select {
					case ch <- data:
					default:
						// Channel full, skip
					}
				}
			}
		}
	}()

	return ch, nil
}

// Unsubscribe unsubscribes from market data for a symbol
func (s *MarketDataServiceImpl) Unsubscribe(ctx context.Context, symbol model.TradeSymbol) error {
	// Simple implementation - just log
	logger.Info("Unsubscribed from market data", "symbol", symbol)
	return nil
}

// StartStreaming starts streaming market data for a symbol
func (s *MarketDataServiceImpl) StartStreaming(ctx context.Context, symbol model.TradeSymbol) error {
	s.streamingMu.Lock()
	defer s.streamingMu.Unlock()

	if s.streaming[symbol] {
		return nil
	}

	if err := s.exchangeStream.Subscribe(ctx, symbol); err != nil {
		return fmt.Errorf("failed to subscribe to exchange: %w", err)
	}

	s.streaming[symbol] = true

	// Start processing stream
	go s.processStream(symbol)

	logger.Info("Started streaming market data", "symbol", symbol)
	return nil
}

// StopStreaming stops streaming market data for a symbol
func (s *MarketDataServiceImpl) StopStreaming(ctx context.Context, symbol model.TradeSymbol) error {
	s.streamingMu.Lock()
	defer s.streamingMu.Unlock()

	if !s.streaming[symbol] {
		return nil
	}

	if err := s.exchangeStream.Unsubscribe(ctx, symbol); err != nil {
		return fmt.Errorf("failed to unsubscribe from exchange: %w", err)
	}

	s.streaming[symbol] = false

	logger.Info("Stopped streaming market data", "symbol", symbol)
	return nil
}

func (s *MarketDataServiceImpl) processStream(symbol model.TradeSymbol) {
	streamCh := s.exchangeStream.GetStreamChannel()

	for {
		select {
		case <-s.ctx.Done():
			return
		case data, ok := <-streamCh:
			if !ok {
				return
			}

			// Filter by symbol if needed
			if data.Symbol != symbol {
				continue
			}

			// Save to cache
			s.marketDataRepo.Save(s.ctx, data)

			// Publish to Redis
			if err := s.publisher.PublishMarketData(s.ctx, data); err != nil {
				logger.Info("Failed to publish market data", "error", err)
			}

			// Broadcast to WebSocket clients
			s.broadcaster.BroadcastMarketData(data)
		}
	}
}

// Shutdown stops all streaming
func (s *MarketDataServiceImpl) Shutdown() {
	s.cancel()
}

// BotServiceImpl implements the BotService interface
type BotServiceImpl struct {
	// savedStates is what the position store holds (see position_store.go),
	// staleStates what could not be removed from it. stateMu guards both.
	stateMu     sync.Mutex
	startMu     sync.Mutex // held by Start
	savedStates map[stateKey][]byte
	staleStates map[stateKey]bool

	botStatusRepo   repository.BotStatusRepository
	orderSignalSub  output.RedisPublisher
	broadcaster     output.WebSocketBroadcaster
	tradingClient   *bitkub.Client
	exchangeManager *exchange.ExchangeManager // pointer so nil comparison works
	isRunning       bool
	runningMu       sync.RWMutex
	// runLoops tracks the trading goroutines of the current run (a fresh
	// WaitGroup per Start). Stop waits on runJoined, closed once that run's
	// loops exit; stopPending stays set until a Stop has seen them exit, so a
	// retried Stop never reports "not running" while a loop is still alive.
	runLoops      *sync.WaitGroup
	tradedMu      sync.Mutex
	tradedSymbols map[model.TradedSymbol]bool
	// asked are orders only the user can settle, answers what they said
	// (see askAboutOrder).
	askMu   sync.Mutex
	asked   map[string]askedOrder
	answers map[string]orderAnswer
	// unresolved holds submissions a stopped loop left with an unknown
	// outcome, keyed by client order ID; Stop looks them up (see
	// reconcileUnresolved). orderLookup builds the exchange view for that.
	unresolved  map[string]unresolvedOrder
	orderLookup func(symbol string) gridExchange
	// exchangeName returns the current provider (a test seam; nil = the
	// exchange manager's).
	exchangeName   func() string
	runJoined      chan struct{}
	runSeq         uint64 // runs started; guarded by runningMu
	stopPending    bool
	stopFinalizing bool
	startedAt      time.Time
	ctx            context.Context
	cancel         context.CancelFunc
	// Grid trading fields
	symbol      string
	quantity    float64
	gridLevels  int
	lowerPrice  float64
	upperPrice  float64
	investment  float64
	botStatus   *model.BotStatus
	tradesCount int
	totalProfit float64
	botMode     model.BotMode // Current operating mode
	// Signal / Auto mode fields
	signalConfig input.SignalConfig
	positions    map[string]*positionInfo // symbol -> position tracking
	// exitRules holds the saved stop-loss/take-profit rules; runOwner is the
	// user who started this run, whose rules apply to it.
	exitRules repository.StopLossTakeProfitRepository
	runOwner  string
	// heldOwners has, per symbol, whose rule protected coins an earlier run
	// bought: it goes on when the user of this run saved none.
	heldOwners map[string]string
}

type positionInfo struct {
	entryPrice  float64
	quantity    float64
	entryTime   time.Time
	safetyCount int
	// peakPrice is the highest price seen since entry, exiting the exit rule
	// that triggered ("" = none), provider the exchange it was bought on.
	peakPrice float64
	exiting   string
	provider  string
	// fees is how much of quantity the exchange kept when it was bought.
	fees float64
	// proof and boughtAt are its last buy (see buyProof, balanceLag).
	proof    buyProof
	boughtAt time.Time
}

// NewBotService creates a new bot service
func NewBotService(
	botStatusRepo repository.BotStatusRepository,
	orderSignalSub output.RedisPublisher,
	broadcaster output.WebSocketBroadcaster,
) *BotServiceImpl {
	return &BotServiceImpl{
		botStatusRepo:  botStatusRepo,
		savedStates:    make(map[stateKey][]byte),
		staleStates:    make(map[stateKey]bool),
		orderSignalSub: orderSignalSub,
		broadcaster:    broadcaster,
		botStatus: &model.BotStatus{
			IsActive:    false,
			TotalTrades: 0,
			TotalProfit: 0,
		},
	}
}

// SetTradingClient sets the bitkub client for grid trading
func (s *BotServiceImpl) SetTradingClient(client *bitkub.Client) {
	s.runningMu.Lock()
	defer s.runningMu.Unlock()
	s.tradingClient = client
}

// SetExchangeManager sets the exchange manager for multi-exchange support
func (s *BotServiceImpl) SetExchangeManager(em *exchange.ExchangeManager) {
	s.runningMu.Lock()
	defer s.runningMu.Unlock()
	s.exchangeManager = em
}

// gridParams is an immutable snapshot of the grid configuration handed to the
// grid loop, so the loop never reads fields that Stop/Start mutate.
type gridParams struct {
	symbol     string
	quantity   float64
	gridLevels int
	lowerPrice float64
	upperPrice float64
	// investment caps the quote notional of grid inventory (0 = no cap).
	investment float64
	// maxPosition caps base inventory (0 = quantity * gridLevels).
	maxPosition float64
}

// resolveBotMode maps optional start parameters to the operating mode.
func resolveBotMode(params *input.BotStartParams) model.BotMode {
	if params != nil && params.BotMode != "" {
		switch params.BotMode {
		case "GRID":
			return model.BotModeGrid
		case "AUTO":
			return model.BotModeAuto
		default:
			return model.BotModeSignal
		}
	}
	if params != nil && params.Symbol != "" {
		return model.BotModeGrid
	}
	return model.BotModeSignal
}

// validateGridParams rejects grid configurations that would make the grid
// loop place orders on every tick (for example gridLevels=0 divides the range
// by zero and turns every price into a BUY signal).
func validateGridParams(params *input.BotStartParams) error {
	if params == nil {
		return fmt.Errorf("grid mode requires parameters")
	}
	if params.Symbol == "" {
		return fmt.Errorf("grid mode requires a symbol")
	}
	if params.Quantity <= 0 {
		return fmt.Errorf("grid quantity must be greater than 0")
	}
	if params.GridLevels < 1 {
		return fmt.Errorf("gridLevels must be at least 1")
	}
	if params.LowerPrice <= 0 || params.UpperPrice <= 0 {
		return fmt.Errorf("grid prices must be greater than 0")
	}
	if params.LowerPrice >= params.UpperPrice {
		return fmt.Errorf("lowerPrice (%.2f) must be less than upperPrice (%.2f)", params.LowerPrice, params.UpperPrice)
	}
	return nil
}

// withSignalDefaults fills unset signal thresholds with conservative defaults.
func withSignalDefaults(cfg input.SignalConfig) input.SignalConfig {
	if cfg.MinStrength <= 0 {
		cfg.MinStrength = 0.5
	}
	if cfg.StopLossPct <= 0 {
		cfg.StopLossPct = 0.05 // 5%
	}
	if cfg.TakeProfitPct <= 0 {
		cfg.TakeProfitPct = 0.10 // 10%
	}
	return cfg
}

// Start starts the trading bot with optional grid trading parameters
func (s *BotServiceImpl) Start(ctx context.Context, params *input.BotStartParams) (err error) {
	// One at a time: a second one must not settle orders the first goes on with.
	s.startMu.Lock()
	defer s.startMu.Unlock()
	s.runningMu.RLock()
	idle := !s.isRunning && !s.stopPending
	s.runningMu.RUnlock()
	mode := resolveBotMode(params)
	var mine map[string]storedState
	var others []stateKey
	var follow map[string]bool
	oldKeys := map[string]bool{} // left positions of other keys
	if idle {
		states, err := s.loadStates(ctx)
		if err != nil {
			return err
		}
		if len(states) > 0 {
			unsure, err := s.unsureOrders(ctx, states)
			if err != nil {
				return err
			}
			symbol := ""
			if params != nil {
				symbol = params.Symbol
			}
			if mine, others, follow, err = s.splitStates(ctx, states, mode, symbol, unsure); err != nil {
				return err
			}
			for _, key := range others {
				oldKeys[key.leftID()] = s.otherAccount(states[key])
			}
		}
		// Cancels what an earlier run left open. What such an order filled is
		// shown to the user before a new run starts.
		fills, open, unread := s.reconcileUnresolved(false, follow)
		if len(fills) > 0 {
			return fmt.Errorf("%w: %s", input.ErrLateFills, strings.Join(fills, ", "))
		}
		if len(open) > 0 { // seen just now: not for the user to confirm away
			return fmt.Errorf("%w: %s", input.ErrOrderOpen, strings.Join(open, ", "))
		}
		if len(unread) > 0 {
			return fmt.Errorf("%w: %s", input.ErrOrderUnread, strings.Join(unread, ", "))
		}
	}
	s.runningMu.Lock()
	defer s.runningMu.Unlock()

	if s.isRunning {
		return fmt.Errorf("bot is already running")
	}
	if s.stopPending {
		return fmt.Errorf("previous run is still stopping")
	}
	// The new run would know nothing of that order, nor protect what it buys.
	left, err := s.leftOrders(ctx)
	if err != nil {
		return err
	}
	left = slices.DeleteFunc(left, func(o model.UnresolvedOrder) bool { return follow[o.ClientOrderID] })
	leftOrders := left
	for _, key := range others {
		left = append(left, model.UnresolvedOrder{Symbol: key.symbol, ClientOrderID: key.leftID(), Exchange: "the " + string(key.mode) + " bot"})
	}
	if len(left) > 0 {
		if params == nil || !allChecked(left, params.CheckedOrders) {
			names := make([]string, len(left))
			for i, o := range left {
				names[i] = fmt.Sprintf("%s %s on %s", o.Symbol, o.ClientOrderID, o.Exchange)
				if oldKeys[o.ClientOrderID] || s.sentWithOtherKeys(o.Exchange, exchange.OrderAccount(o.ClientOrderID)) {
					names[i] += " (WITH OTHER EXCHANGE KEYS THAN THOSE IN USE: check the account of the old keys)"
				}
			}
			return &input.OrdersLeftError{Orders: left, Detail: strings.Join(names, ", ")}
		}
	}
	s.runLoops = &sync.WaitGroup{}

	if mode == model.BotModeGrid {
		if err := validateGridParams(params); err != nil {
			return fmt.Errorf("invalid grid parameters: %w", err)
		}
	}

	if err := s.botStatusRepo.SetActive(ctx, true); err != nil {
		return fmt.Errorf("failed to update bot status: %w", err)
	}

	// Traded symbols accumulate (and persist across restarts): an earlier
	// run's orders may still be open, so a new Start never drops them from
	// the kill switch's drain list. No symbol record, no run.
	startSymbol := ""
	if params != nil {
		startSymbol = params.Symbol
	}
	if mode == model.BotModeAuto && params != nil {
		startSymbol = autoModeSymbol(params.SignalConfig)
	}
	if err := s.noteTradedSymbol(ctx, startSymbol, s.exchangeLocked()); err != nil {
		if rbErr := s.botStatusRepo.SetActive(ctx, false); rbErr != nil {
			logger.Error("Failed to roll back bot status", "error", rbErr)
		}
		return fmt.Errorf("failed to record traded symbol: %w", err)
	}

	// Confirmed above, and nothing can fail any more.
	s.forgetLeftOrders(leftOrders)
	for _, key := range others {
		logger.Warn("Position of an earlier run set aside by the user", "symbol", key.symbol, "mode", key.mode)
		_ = s.dropState(key.mode, key.symbol)
	}
	runCtx, cancel := context.WithCancel(context.Background())
	s.ctx, s.cancel = runCtx, cancel
	s.isRunning = true
	s.runSeq++
	s.startedAt = time.Now()
	s.positions = make(map[string]*positionInfo)
	s.askMu.Lock()
	s.asked, s.answers = nil, nil
	s.askMu.Unlock()
	s.botMode = mode
	s.runOwner = ""
	if params != nil {
		s.runOwner = params.StartedBy
	}
	s.heldOwners = map[string]string{}
	for sym, st := range mine {
		s.heldOwners[sym] = st.Owner
	}
	if params != nil && (params.BotMode == "SIGNAL" || params.BotMode == "AUTO") {
		s.signalConfig = params.SignalConfig
	}

	// Broadcast status update
	startedAt := s.startedAt
	s.broadcaster.BroadcastBotStatus(&model.BotStatus{
		IsActive:  true,
		StartedAt: &startedAt,
		BotMode:   s.botMode,
	})

	// Start appropriate mode. Each loop receives its own context and config
	// snapshot so a later Stop/Start cannot leak state into a stale goroutine.
	switch s.botMode {
	case model.BotModeGrid:
		s.startGridMode(runCtx, params, mine[params.Symbol])
	case model.BotModeSignal:
		s.startSignalMode(runCtx)
	case model.BotModeAuto:
		s.startAutoMode(runCtx, mine)
	}

	return nil
}

// startGridMode must be called with runningMu held.
func (s *BotServiceImpl) startGridMode(ctx context.Context, params *input.BotStartParams, held storedState) {
	s.symbol = params.Symbol
	s.quantity = params.Quantity
	s.gridLevels = params.GridLevels
	s.lowerPrice = params.LowerPrice
	s.upperPrice = params.UpperPrice
	s.investment = params.Investment
	s.tradesCount = 0
	s.totalProfit = 0

	grid := gridParams{
		symbol:     params.Symbol,
		quantity:   params.Quantity,
		gridLevels: params.GridLevels,
		lowerPrice: params.LowerPrice,
		upperPrice: params.UpperPrice,
		investment: params.Investment,
	}

	// Test API connection first
	if s.tradingClient != nil {
		_, err := s.tradingClient.GetBalances()
		if err != nil {
			logger.Error("Failed to connect to exchange for grid trading", "error", err)
		}
	}

	s.broadcaster.BroadcastBotActivity(&model.BotActivity{
		Timestamp: time.Now(),
		Activity:  "STARTED",
		Symbol:    params.Symbol,
		Message:   "Grid bot started",
		Level:     "success",
	})

	logger.Info("Grid trading bot started", "symbol", grid.symbol, "grid_levels", grid.gridLevels)
	if held.holds() {
		s.reportResumed(params.Symbol, held)
	}
	s.goLoop(func() { s.gridTradingLoop(ctx, grid, held) })
}

// startSignalMode must be called with runningMu held.
func (s *BotServiceImpl) startSignalMode(ctx context.Context) {
	s.broadcaster.BroadcastBotActivity(&model.BotActivity{
		Timestamp: time.Now(),
		Activity:  "STARTED",
		Message:   "Signal bot started — listening for signals",
		Level:     "info",
	})

	logger.Info("Trading bot started (signal mode)")
	cfg := withSignalDefaults(s.signalConfig)
	s.goLoop(func() { s.listenForOrderSignals(ctx, cfg) })
}

// startAutoMode must be called with runningMu held.
func (s *BotServiceImpl) startAutoMode(ctx context.Context, held map[string]storedState) {
	symbol := autoModeSymbol(s.signalConfig)
	s.symbol = symbol

	s.broadcaster.BroadcastBotActivity(&model.BotActivity{
		Timestamp: time.Now(),
		Activity:  "STARTED",
		Symbol:    symbol,
		Message: fmt.Sprintf("Auto-adjust bot started (risk: %s, SL: %.1f%%, TP: %.1f%%)",
			s.signalConfig.RiskLevel, s.signalConfig.StopLossPct*100, s.signalConfig.TakeProfitPct*100),
		Level: "success",
	})

	logger.Info("Auto-adjust bot started", "symbol", symbol, "risk", s.signalConfig.RiskLevel)
	cfg := withSignalDefaults(s.signalConfig)
	pending := map[string]*gridPendingOrder{}
	for sym, st := range held {
		if st.Quantity > positionEpsilon {
			s.positions[sym] = st.position()
		}
		if st.Pending != nil {
			pending[sym] = st.Pending.pending()
		}
		s.reportResumed(sym, st)
	}
	s.goLoop(func() { s.autoTradingLoop(ctx, cfg, pending) })
}

// ErrBotStopTimeout means Stop cancelled the run but a trading loop did not
// exit within botStopJoinTimeout, so an order may still be in flight.
var ErrBotStopTimeout = errors.New("bot stop: trading loop did not exit in time")

// botStopJoinTimeout bounds how long Stop waits for the loops to exit.
var botStopJoinTimeout = 30 * time.Second

// autoModeSymbol is the symbol an auto-mode run trades.
func autoModeSymbol(cfg input.SignalConfig) string {
	if cfg.Symbol == "" {
		return "BTCUSDT"
	}
	return cfg.Symbol
}

// tradedSymbolPersistTimeout bounds one durable symbol write. Start makes it
// while holding runningMu, so a stalled database must not hold that lock (and
// with it Stop) for long.
var tradedSymbolPersistTimeout = 3 * time.Second

// noteTradedSymbol records a symbol the bot may hold orders on, durably when
// the status repository can store it. Callers place no order for the symbol
// if this fails.
// RecordTradedSymbol durably notes that an order for symbol is about to go
// to exchange, for orders placed outside the bot loops (the strategy's
// grid places through the trade API): the kill switch drains by it.
func (s *BotServiceImpl) RecordTradedSymbol(ctx context.Context, symbol, exchange string) error {
	return s.noteTradedSymbol(ctx, symbol, exchange)
}

func (s *BotServiceImpl) noteTradedSymbol(ctx context.Context, symbol, exchange string) error {
	if symbol == "" {
		return nil
	}
	key := model.TradedSymbol{Symbol: symbol, Exchange: exchange}
	store, hasStore := s.botStatusRepo.(repository.TradedSymbolStore)
	if !hasStore {
		s.tradedMu.Lock()
		known := s.tradedSymbols[key]
		s.tradedMu.Unlock()
		if known {
			return nil
		}
	}
	// With a store every call writes (an idempotent upsert): an operator may
	// have deleted the row, and the kill switch drains from the store.
	// The write runs without tradedMu so status reads are not stuck behind it.
	if hasStore {
		writeCtx, cancel := context.WithTimeout(ctx, tradedSymbolPersistTimeout)
		err := store.AddTradedSymbol(writeCtx, key.Symbol, key.Exchange)
		cancel()
		if err != nil {
			return err
		}
	}
	s.tradedMu.Lock()
	defer s.tradedMu.Unlock()
	if s.tradedSymbols == nil {
		s.tradedSymbols = make(map[model.TradedSymbol]bool)
	}
	s.tradedSymbols[key] = true
	return nil
}

// currentExchange names the provider orders go to now ("" when unknown).
// Callers must not hold runningMu; exchangeLocked is for those that do.
func (s *BotServiceImpl) currentExchange() string {
	s.runningMu.RLock()
	defer s.runningMu.RUnlock()
	return s.exchangeLocked()
}

func (s *BotServiceImpl) exchangeLocked() string {
	if s.exchangeName != nil {
		return s.exchangeName()
	}
	if s.exchangeManager != nil {
		return string(s.exchangeManager.GetCurrentProvider())
	}
	if s.tradingClient != nil {
		return string(config.ExchangeBitkub) // the direct client is Bitkub
	}
	return ""
}

// unknownExchange marks a traded symbol whose exchange was not recorded.
const unknownExchange = "unknown"

// tradedSymbolList returns every traded symbol and the exchanges they were
// traded on. With a store, its rows are the truth (the in-memory cache only
// holds rows written there, and an operator may delete acknowledged ones);
// without one, this process's own record.
func (s *BotServiceImpl) tradedSymbolList(ctx context.Context) ([]string, []string, error) {
	seen, err := s.tradedSet(ctx)
	if err != nil {
		return nil, nil, err
	}
	symbols, exchanges := map[string]bool{}, map[string]bool{}
	for ts := range seen {
		symbols[ts.Symbol] = true
		if ts.Exchange == "" {
			exchanges[unknownExchange] = true
		} else {
			exchanges[ts.Exchange] = true
		}
	}
	return sortedKeys(symbols), sortedKeys(exchanges), nil
}

// TradedSymbolsOn lists the symbols any bot traded on exchange, with those of
// which the exchange was not recorded.
func (s *BotServiceImpl) TradedSymbolsOn(ctx context.Context, exchange string) ([]string, error) {
	seen, err := s.tradedSet(ctx)
	if err != nil {
		return nil, err
	}
	symbols := map[string]bool{}
	for ts := range seen {
		if ts.Exchange == exchange || ts.Exchange == "" {
			symbols[ts.Symbol] = true
		}
	}
	return sortedKeys(symbols), nil
}

func (s *BotServiceImpl) tradedSet(ctx context.Context) (map[model.TradedSymbol]bool, error) {
	seen := map[model.TradedSymbol]bool{}
	if store, ok := s.botStatusRepo.(repository.TradedSymbolStore); ok {
		stored, err := store.ListTradedSymbols(ctx)
		if err != nil {
			return nil, err
		}
		for _, ts := range stored {
			seen[ts] = true
		}
	} else {
		s.tradedMu.Lock()
		for ts := range s.tradedSymbols {
			seen[ts] = true
		}
		s.tradedMu.Unlock()
	}
	return seen, nil
}

func sortedKeys(m map[string]bool) []string {
	out := make([]string, 0, len(m))
	for k := range m {
		out = append(out, k)
	}
	sort.Strings(out)
	return out
}

// unresolvedOrder is a submission whose outcome no loop will reconcile any
// more because its run stopped.
type unresolvedOrder struct {
	symbol        string
	clientOrderID string
	submittedAt   time.Time
	provider      string
	// stored is set for the record of an earlier process.
	stored bool
	// cancelUnsure: see gridPendingOrder.
	cancelUnsure bool
	// sale: a miss does not clear it, see sellsOnce.
	sale bool
}

// leftOrders names the orders of earlier runs whose end is not known yet, the
// stored ones of an earlier process too.
func (s *BotServiceImpl) leftOrders(ctx context.Context) ([]model.UnresolvedOrder, error) {
	ctx, cancel := context.WithTimeout(ctx, tradedSymbolPersistTimeout)
	defer cancel()
	left, err := s.unresolvedOrderList(ctx)
	if err != nil {
		return nil, fmt.Errorf("the orders of the previous run cannot be read: %w", err)
	}
	return left, nil
}

// allChecked reports whether the user confirmed every one of these orders.
// One sent just now may not show yet, so it cannot be confirmed yet.
func allChecked(left []model.UnresolvedOrder, checked []string) bool {
	for _, o := range left {
		if time.Since(o.SubmittedAt) < gridUnknownGrace || !slices.Contains(checked, o.ClientOrderID) {
			return false
		}
	}
	return true
}

// forgetLeftOrders drops them once the user has checked them on the exchange.
func (s *BotServiceImpl) forgetLeftOrders(left []model.UnresolvedOrder) {
	for _, o := range left {
		logger.Warn("Order of an earlier run set aside by the user", "symbol", o.Symbol, "clientOrderId", o.ClientOrderID, "exchange", o.Exchange)
		s.tradedMu.Lock()
		delete(s.unresolved, o.ClientOrderID)
		s.tradedMu.Unlock()
		s.settleSubmission(o.Symbol, &gridPendingOrder{clientOrderID: o.ClientOrderID}, false)
	}
}

// botStopCancelTimeout bounds how long a stopping loop cancels its orders.
var botStopCancelTimeout = 8 * time.Second

// closeOrders cancels the orders a stopping loop leaves open: nothing would
// look after what they buy later. One that is not final afterwards goes to Stop
// (see parkUnknownOrders), which tries again. The run's context is cancelled,
// so it uses its own.
func (s *BotServiceImpl) closeOrders(orders map[string]*gridPendingOrder) {
	ctx, cancel := context.WithTimeout(context.Background(), botStopCancelTimeout)
	defer cancel()
	for symbol, o := range orders {
		if o == nil {
			continue
		}
		if report, final := s.cancelAndLookup(ctx, symbol, o); final {
			o.note(report)
			s.settleSubmission(symbol, o, false)
			if o.side == "BUY" && o.executedQty > 0 {
				s.reportUnwatched(symbol, o.executedQty)
			}
			continue
		}
		if !o.unknown {
			// From here on it is followed like one. The exchange had it, so a
			// miss does not prove that it never did.
			o.unknown, o.cancelUnsure = true, true
			s.settleSubmission(symbol, o, true)
		}
		s.parkUnknownOrders(symbol, o)
	}
}

// noteCancel records, before a cancel is sent, that one was: a run after a
// crash must not take a miss for an order that was never placed.
func (s *BotServiceImpl) noteCancel(symbol string, o *gridPendingOrder) {
	if !o.cancelUnsure {
		o.cancelUnsure = true
		s.settleSubmission(symbol, o, true)
	}
}

// cancelAndLookup cancels one order and reports whether it is final now.
func (s *BotServiceImpl) cancelAndLookup(ctx context.Context, symbol string, o *gridPendingOrder) (gridOrderReport, bool) {
	ex := s.lookupFor(symbol)
	if o.unknown {
		// Learns the exchange's own ID, if there is one, before it is recorded.
		_, _ = ex.lookup(ctx, o.provider, o.clientOrderID, o.submittedAt)
	}
	s.noteCancel(symbol, o)
	if err := ex.cancel(ctx, o.provider, o.clientOrderID, o.submittedAt); err != nil {
		logger.Warn("Order not cancelled at stop", "symbol", symbol, "clientOrderId", o.clientOrderID, "error", err)
	}
	report, err := ex.lookup(ctx, o.provider, o.clientOrderID, o.submittedAt)
	return report, err == nil && (report.state == gridOrderFilled || report.state == gridOrderDone)
}

// reportUnwatched says that coins this run bought have no stop-loss any more.
func (s *BotServiceImpl) reportUnwatched(symbol string, quantity float64) {
	if quantity <= positionEpsilon {
		return
	}
	s.broadcaster.BroadcastBotActivity(&model.BotActivity{
		Timestamp: time.Now(),
		Activity:  "STOPPED",
		Symbol:    symbol,
		Message:   fmt.Sprintf("The bot stopped and still holds %.8f bought in this run; no stop-loss or take-profit watches it any more", quantity),
		Level:     "warning",
	})
}

// botStopReconcileTimeout bounds the order lookups one Stop makes.
var botStopReconcileTimeout = 5 * time.Second

// afterStopJoin is a test seam run after Stop has joined the loops.
var afterStopJoin = func() {}

// parkUnknownOrders hands a stopping loop's unknown submissions to Stop.
// Confirmed orders are skipped: the exchange lists them as open orders.
func (s *BotServiceImpl) parkUnknownOrders(symbol string, orders ...*gridPendingOrder) {
	s.tradedMu.Lock()
	defer s.tradedMu.Unlock()
	for _, o := range orders {
		if o == nil || !o.unknown {
			continue
		}
		if s.unresolved == nil {
			s.unresolved = make(map[string]unresolvedOrder)
		}
		s.unresolved[o.clientOrderID] = unresolvedOrder{symbol: symbol, clientOrderID: o.clientOrderID, submittedAt: o.submittedAt, provider: o.provider, cancelUnsure: o.cancelUnsure, sale: o.sellsOnce()}
	}
}

// noteSubmission durably records a submission before it is sent, so an
// order whose outcome is not known yet survives a backend restart. An order
// it cannot record is not sent.
func (s *BotServiceImpl) noteSubmission(ctx context.Context, symbol string, o *gridPendingOrder) error {
	store, ok := s.botStatusRepo.(repository.UnresolvedOrderStore)
	if !ok {
		return nil
	}
	writeCtx, cancel := context.WithTimeout(ctx, tradedSymbolPersistTimeout)
	defer cancel()
	if err := store.SaveUnresolvedOrder(writeCtx, model.UnresolvedOrder{Symbol: symbol, ClientOrderID: o.clientOrderID, Exchange: o.provider, SubmittedAt: o.recordedAt(), Ref: exchange.OrderRef(symbol, o.clientOrderID)}); err != nil {
		// %v, not %w: a timeout here must not read as an unknown exchange outcome.
		return fmt.Errorf("submission not recorded, order not placed: %v", err)
	}
	return nil
}

// settleSubmission follows a submission up after an exchange answer: a
// still-unknown one keeps its record (now naming its exchange), any other
// drops it. A failed delete only leaves a record that Stop resolves.
func (s *BotServiceImpl) settleSubmission(symbol string, o *gridPendingOrder, unknown bool) {
	store, ok := s.botStatusRepo.(repository.UnresolvedOrderStore)
	if !ok {
		return
	}
	ctx, cancel := context.WithTimeout(context.Background(), tradedSymbolPersistTimeout)
	defer cancel()
	var err error
	if unknown {
		err = store.SaveUnresolvedOrder(ctx, model.UnresolvedOrder{Symbol: symbol, ClientOrderID: o.clientOrderID, Exchange: o.provider, SubmittedAt: o.recordedAt(), Ref: exchange.OrderRef(symbol, o.clientOrderID)})
	} else {
		err = store.DeleteUnresolvedOrder(ctx, o.clientOrderID)
	}
	if err != nil {
		logger.Warn("Unresolved order record not updated", "symbol", symbol, "clientOrderId", o.clientOrderID, "error", err)
	}
}

// endSubmission drops the record of an order the loop is done with, but keeps
// that of a lost one (see giveUp).
func (s *BotServiceImpl) endSubmission(symbol string, o *gridPendingOrder) {
	if o.lost {
		s.parkUnknownOrders(symbol, o)
	}
	s.settleSubmission(symbol, o, o.lost)
}

// unsureShift marks a stored record as CancelUnsure without another column: its
// submission time is moved this far ahead, twice as far for a sale.
// storedUnresolved undoes it.
const unsureShift = 100 * 365 * 24 * time.Hour

// recordedAt is the submission time as the record keeps it. A sale is marked
// too: after a crash or a Stop a miss must not clear it (see sellsOnce), or the
// kill switch would call the bot contained with that sale unanswered.
func (o *gridPendingOrder) recordedAt() time.Time {
	switch {
	case o.cancelUnsure:
		return o.submittedAt.Add(unsureShift)
	case o.sellsOnce():
		return o.submittedAt.Add(2 * unsureShift)
	}
	return o.submittedAt
}

// storedUnresolved lists the durable submission records (none without a store).
func (s *BotServiceImpl) storedUnresolved(ctx context.Context) ([]model.UnresolvedOrder, error) {
	store, ok := s.botStatusRepo.(repository.UnresolvedOrderStore)
	if !ok {
		return nil, nil
	}
	orders, err := store.ListUnresolvedOrders(ctx)
	out := make([]model.UnresolvedOrder, 0, len(orders))
	for _, o := range orders {
		switch ahead := time.Until(o.SubmittedAt); {
		case ahead > unsureShift+unsureShift/2:
			o.SubmittedAt, o.Sale = o.SubmittedAt.Add(-2*unsureShift), true
		case ahead > unsureShift/2:
			o.SubmittedAt, o.CancelUnsure = o.SubmittedAt.Add(-unsureShift), true
		}
		exchange.RestoreOrderRef(o.Symbol, o.ClientOrderID, o.Ref)
		out = append(out, o)
	}
	return out, err
}

// reconcileUnresolved looks every parked submission up with a context of its
// own (the run's is cancelled). An order the exchange knows in any state is
// resolved, except an open one: that is cancelled, and kept until it is final. One
// still not found after gridUnknownGrace never reached the exchange.
// It returns, and reports, what such orders had filled, and which are open and
// could not be cancelled. Without believeMiss a
// record of an earlier process is kept when nothing is found: Binance TH gives a
// cancelled order another ID, so it may have filled in part. The user is asked.
//
// The orders in follow are left to the run about to start. unread are orders the
// exchange once had and that could not be looked up now.
func (s *BotServiceImpl) reconcileUnresolved(believeMiss bool, follow map[string]bool) (fills, stillOpen, unread []string) {
	ctx, cancel := context.WithTimeout(context.Background(), botStopReconcileTimeout)
	defer cancel()
	// Records from an earlier process too: their submissions may go live.
	stored, err := s.storedUnresolved(ctx)
	if err != nil {
		logger.Warn("Stored unresolved orders unreadable", "error", err)
	}
	s.tradedMu.Lock()
	orders := make([]unresolvedOrder, 0, len(s.unresolved)+len(stored))
	for _, o := range s.unresolved {
		orders = append(orders, o)
	}
	for _, o := range stored {
		if _, ok := s.unresolved[o.ClientOrderID]; !ok {
			orders = append(orders, unresolvedOrder{symbol: o.Symbol, clientOrderID: o.ClientOrderID, submittedAt: o.SubmittedAt, provider: o.Exchange, stored: true, cancelUnsure: o.CancelUnsure, sale: o.Sale})
		}
	}
	s.tradedMu.Unlock()
	for _, o := range orders {
		// A retried or late Stop leaves the orders of a run that began since.
		s.runningMu.RLock()
		current := s.isRunning && !o.submittedAt.Before(s.startedAt)
		s.runningMu.RUnlock()
		if current || follow[o.clientOrderID] {
			continue
		}
		ex := s.lookupFor(o.symbol)
		report, err := ex.lookup(ctx, o.provider, o.clientOrderID, o.submittedAt)
		if err != nil {
			logger.Warn("Unknown order still unresolved after stop", "symbol", o.symbol, "clientOrderId", o.clientOrderID, "error", err)
			if uncheckable(ex, o, err) {
				unread = append(unread, fmt.Sprintf("%s %s on %s", o.symbol, o.clientOrderID, o.provider))
			}
			continue
		}
		if report.state == gridOrderOpen {
			var final bool
			open := &gridPendingOrder{clientOrderID: o.clientOrderID, provider: o.provider, submittedAt: o.submittedAt, unknown: true, cancelUnsure: o.cancelUnsure}
			if report, final = s.cancelAndLookup(ctx, o.symbol, open); !final {
				s.parkUnknownOrders(o.symbol, open)
				stillOpen = append(stillOpen, fmt.Sprintf("%s %s on %s", o.symbol, o.clientOrderID, o.provider))
				continue
			}
		}
		if report.state == gridOrderNotFound && (time.Since(o.submittedAt) < gridUnknownGrace || o.stored && !believeMiss || o.cancelUnsure || o.sale) {
			continue
		}
		s.tradedMu.Lock()
		delete(s.unresolved, o.clientOrderID)
		s.tradedMu.Unlock()
		s.settleSubmission(o.symbol, &gridPendingOrder{clientOrderID: o.clientOrderID}, false)
		if report.executedQty > 0 {
			fill := fmt.Sprintf("%s %s on %s filled %.8f", o.symbol, o.clientOrderID, o.provider, report.executedQty)
			fills = append(fills, fill)
			s.broadcaster.BroadcastBotActivity(&model.BotActivity{
				Timestamp: time.Now(),
				Activity:  "STOPPED",
				Symbol:    o.symbol,
				Message:   "An order of an earlier run went through: " + fill + ". If it was a buy, no stop-loss watches those coins",
				Level:     "warning",
			})
		}
	}
	return fills, stillOpen, unread
}

// liveExchange is the exchange view for orders of one symbol; each order
// records the exchange it goes to just before it is submitted.
func (s *BotServiceImpl) liveExchange(ctx context.Context, symbol string, manager *exchange.ExchangeManager, client *bitkub.Client) *liveGridExchange {
	return &liveGridExchange{
		symbol:  symbol,
		manager: manager,
		client:  client,
		record:  func(ex string) error { return s.noteTradedSymbol(ctx, symbol, ex) },
	}
}

func (s *BotServiceImpl) lookupFor(symbol string) gridExchange {
	if s.orderLookup != nil {
		return s.orderLookup(symbol)
	}
	s.runningMu.RLock()
	defer s.runningMu.RUnlock()
	return &liveGridExchange{symbol: symbol, manager: s.exchangeManager.Snapshot(), client: s.tradingClient}
}

func (s *BotServiceImpl) unresolvedOrderList(ctx context.Context) ([]model.UnresolvedOrder, error) {
	// Fewer than there are would let the kill switch report success while
	// one may still go live, so an unreadable store fails the read.
	stored, err := s.storedUnresolved(ctx)
	if err != nil {
		return nil, err
	}
	s.tradedMu.Lock()
	defer s.tradedMu.Unlock()
	seen := map[string]bool{}
	out := make([]model.UnresolvedOrder, 0, len(s.unresolved)+len(stored))
	for _, o := range s.unresolved {
		seen[o.clientOrderID] = true
		out = append(out, model.UnresolvedOrder{Symbol: o.symbol, ClientOrderID: o.clientOrderID, Exchange: o.provider, SubmittedAt: o.submittedAt, CancelUnsure: o.cancelUnsure, Sale: o.sale})
	}
	for _, o := range stored {
		if !seen[o.ClientOrderID] {
			out = append(out, o)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].ClientOrderID < out[j].ClientOrderID })
	return out, nil
}

// goLoop runs a trading loop of the current run. Callers hold runningMu.
func (s *BotServiceImpl) goLoop(fn func()) {
	if s.runLoops == nil {
		s.runLoops = &sync.WaitGroup{}
	}
	wg := s.runLoops
	wg.Add(1)
	go func() {
		defer wg.Done()
		fn()
	}()
}

// Stop stops the trading bot and waits for its loops to exit. The loops take
// runningMu, so the wait happens after the lock is released.
func (s *BotServiceImpl) Stop(ctx context.Context) error {
	s.runningMu.Lock()
	switch {
	case s.isRunning:
		s.cancel()
		s.isRunning = false
		// Reset grid trading state
		s.symbol = ""
		s.quantity = 0
		s.gridLevels = 0
		s.lowerPrice = 0
		s.upperPrice = 0
		s.investment = 0
		s.signalConfig = input.SignalConfig{}
		held := s.positions
		s.positions = make(map[string]*positionInfo)
		defer func() {
			for symbol, pos := range held {
				s.reportUnwatched(symbol, pos.quantity)
			}
		}()

		wg := s.runLoops
		joined := make(chan struct{})
		go func() {
			if wg != nil {
				wg.Wait()
			}
			close(joined)
		}()
		s.runJoined = joined
		s.stopPending = true
	case !s.stopPending:
		s.runningMu.Unlock()
		return s.stopIdle(ctx)
	}
	joined := s.runJoined
	s.runningMu.Unlock()

	select {
	case <-joined:
	case <-time.After(botStopJoinTimeout):
		logger.Error("Trading loop did not exit after stop", "timeout", botStopJoinTimeout)
		return ErrBotStopTimeout
	}
	afterStopJoin()

	s.runningMu.Lock()
	// Only the run this call joined may be finalized: a later run may have
	// started and begun stopping while this waiter was paused.
	finish := s.stopPending && !s.stopFinalizing && s.runJoined == joined
	s.stopFinalizing = s.stopFinalizing || finish
	s.runningMu.Unlock()
	if !finish {
		return nil // a concurrent Stop is completing it
	}
	// Start stays refused (stopPending) until the stopped status is written,
	// so a new run's "active" cannot be overwritten by this stop.
	defer func() {
		s.runningMu.Lock()
		s.stopPending, s.stopFinalizing = false, false
		s.runningMu.Unlock()
	}()
	s.reconcileUnresolved(true, nil)

	if err := s.botStatusRepo.SetActive(ctx, false); err != nil {
		return fmt.Errorf("failed to update bot status: %w", err)
	}

	// Broadcast status update
	stoppedAt := time.Now()
	s.broadcaster.BroadcastBotStatus(&model.BotStatus{
		IsActive:  false,
		StoppedAt: &stoppedAt,
	})

	logger.Info("Trading bot stopped")
	if err := s.dropStale(); err != nil {
		return fmt.Errorf("the bot is stopped, but would take its coins up again after a restart; stop it once more: %w", err)
	}
	return nil
}

// stopIdle is Stop with no run: a kill retry, or a stop after a crash. It
// re-checks what an earlier stop left unresolved, and lets go of what the
// crashed run held. A Start under way is waited for, and then stopped.
func (s *BotServiceImpl) stopIdle(ctx context.Context) error {
	s.startMu.Lock()
	s.runningMu.RLock()
	idle := !s.isRunning && !s.stopPending
	s.runningMu.RUnlock()
	if !idle {
		s.startMu.Unlock()
		return s.Stop(ctx)
	}
	defer s.startMu.Unlock()
	s.reconcileUnresolved(true, nil)
	if err := s.dropAllStates(ctx); err != nil {
		return err
	}
	return input.ErrBotNotRunning
}

// GetStatus retrieves the current bot status
func (s *BotServiceImpl) GetStatus(ctx context.Context) (*model.BotStatus, error) {
	status, err := s.botStatusRepo.Get(ctx)
	if err != nil {
		return nil, err
	}
	// The run counter and run state are read before the symbols: a run that
	// starts after this read moves the counter past the one reported, and
	// one active or still stopping now is reported active, so a kill switch
	// comparing counters never takes an older symbol list as complete.
	s.runningMu.RLock()
	seqBefore, busyBefore := s.runSeq, s.isRunning || s.stopPending
	s.runningMu.RUnlock()
	// Fewer symbols than were traded would let the kill switch skip live
	// orders, so an unreadable list fails the status read.
	symbols, exchanges, err := s.tradedSymbolList(ctx)
	if err != nil {
		return nil, fmt.Errorf("failed to read traded symbols: %w", err)
	}
	status.Symbols = symbols
	status.TradedExchanges = exchanges
	status.Exchange = s.currentExchange()
	unresolved, err := s.unresolvedOrderList(ctx)
	if err != nil {
		return nil, fmt.Errorf("failed to read unresolved orders: %w", err)
	}
	status.UnresolvedOrders = unresolved
	if status.HeldCoins, err = s.heldCoins(ctx); err != nil {
		// Not an error: the kill switch needs the rest of the status.
		logger.Warn("Held coins not known", "error", err)
		status.HeldUnknown = true
	}

	s.runningMu.RLock()
	// A run that started during the read may have placed orders after a
	// drain: report it active, keeping the pre-read counter for the list.
	status.IsActive = s.isRunning || busyBefore || s.runSeq != seqBefore
	status.RunSeq = seqBefore
	// Include trading stats if available
	status.TotalTrades = s.botStatus.TotalTrades
	status.TotalProfit = s.botStatus.TotalProfit
	status.BotMode = s.botMode
	if s.isRunning {
		status.Symbol = s.symbol
		startedAt := s.startedAt
		status.StartedAt = &startedAt
		status.UnsureOrders = s.ordersToAnswer()
	}
	s.runningMu.RUnlock()

	return status, nil
}

// IsRunning checks if the bot is currently running
func (s *BotServiceImpl) IsRunning(ctx context.Context) bool {
	s.runningMu.RLock()
	defer s.runningMu.RUnlock()
	return s.isRunning
}

func (s *BotServiceImpl) listenForOrderSignals(ctx context.Context, cfg input.SignalConfig) {
	logger.Info("Listening for order signals from strategy service")

	signalChan, err := s.orderSignalSub.SubscribeOrderSignals(ctx)
	if err != nil {
		logger.Error("Failed to subscribe to order signals", "error", err)
		return
	}
	orders := newSignalOrderBook()
	defer s.parkSignalOrders(orders)

	for {
		select {
		case <-ctx.Done():
			logger.Info("Signal listener stopped (context cancelled)")
			return
		case signal, ok := <-signalChan:
			if !ok {
				logger.Error("Signal channel closed")
				return
			}

			if signal.Strength < cfg.MinStrength {
				s.broadcaster.BroadcastBotActivity(&model.BotActivity{
					Timestamp: time.Now(),
					Activity:  "FILTERED",
					Symbol:    string(signal.Symbol),
					Message:   fmt.Sprintf("Signal filtered (strength %.2f < %.2f)", signal.Strength, cfg.MinStrength),
					Level:     "warning",
				})
				continue
			}

			s.broadcaster.BroadcastBotActivity(&model.BotActivity{
				Timestamp: time.Now(),
				Activity:  "SIGNAL_RECEIVED",
				Symbol:    string(signal.Symbol),
				Message:   fmt.Sprintf("%s signal for %s (strength %.2f): %s", signal.Side, signal.Symbol, signal.Strength, signal.Reason),
				Level:     "info",
			})

			// Execute the trade
			s.executeSignalTrade(ctx, orders, string(signal.Symbol), string(signal.Side), cfg)
		}
	}
}

// parkSignalOrders hands a stopping signal/auto loop's unknown orders to Stop.
func (s *BotServiceImpl) parkSignalOrders(orders *signalOrderBook) {
	s.closeOrders(orders.pending)
}

// autoTradingLoop combines signal-based entry with auto-adjust stop-loss/take-profit
func (s *BotServiceImpl) autoTradingLoop(ctx context.Context, cfg input.SignalConfig, pending map[string]*gridPendingOrder) {
	// Without signals the loop still protects what is held, and subscribes again
	// on the ticker. A nil channel is never ready.
	// Subscribing can hang, so the loop does not wait for it.
	var signalChan <-chan *output.OrderSignal
	subscribed, subscribing := make(chan (<-chan *output.OrderSignal), 1), false
	subscribe := func() {
		if subscribing {
			return
		}
		subscribing = true
		go func() {
			ch, err := s.orderSignalSub.SubscribeOrderSignals(ctx)
			if err != nil {
				logger.Error("Failed to subscribe to order signals for auto mode", "error", err)
				ch = nil
			}
			subscribed <- ch
		}()
	}
	subscribe()
	orders := newSignalOrderBook()
	for symbol, order := range pending {
		orders.pending[symbol] = order
	}
	defer func() {
		s.parkSignalOrders(orders)
		if ctx.Err() != nil { // stopped by the user, who was told what is held
			for _, symbol := range s.savedSymbols(model.BotModeAuto) {
				_ = s.dropState(model.BotModeAuto, symbol)
			}
		}
	}()

	// Price check ticker for stop-loss/take-profit monitoring
	priceTicker := time.NewTicker(10 * time.Second)
	defer priceTicker.Stop()

	for {
		select {
		case <-ctx.Done():
			logger.Info("Auto bot stopped (context cancelled)")
			return
		case signalChan = <-subscribed:
			subscribing = false
		case signal, ok := <-signalChan:
			if !ok {
				signalChan = nil
				continue
			}
			if signal.Strength < cfg.MinStrength {
				continue
			}
			s.handleAutoSignal(ctx, orders, signal, cfg)
			s.saveAllAuto(orders)
		case <-priceTicker.C:
			s.checkStopLossTakeProfit(ctx, orders, cfg)
			s.saveAllAuto(orders)
			if signalChan == nil {
				subscribe()
			}
		}
	}
}

func (s *BotServiceImpl) hasPosition(symbol string) bool {
	s.runningMu.RLock()
	defer s.runningMu.RUnlock()
	_, exists := s.positions[symbol]
	return exists
}

func (s *BotServiceImpl) handleAutoSignal(ctx context.Context, orders *signalOrderBook, signal *output.OrderSignal, cfg input.SignalConfig) {
	symbol := string(signal.Symbol)

	// BUY signal — open position
	if signal.Side == model.SideBuy {
		if s.hasPosition(symbol) {
			s.broadcaster.BroadcastBotActivity(&model.BotActivity{
				Timestamp: time.Now(),
				Activity:  "WAITING",
				Symbol:    symbol,
				Message:   "Already have open position, skipping BUY",
				Level:     "info",
			})
			return
		}

		s.executeSignalTrade(ctx, orders, symbol, string(signal.Side), cfg)
		return
	}

	// SELL signal — close position if open
	if signal.Side == model.SideSell {
		if !s.hasPosition(symbol) {
			return // no position to close
		}

		if !s.executeSignalTrade(ctx, orders, symbol, string(signal.Side), cfg) {
			return // keep tracking the position; the exit did not go through
		}

		// The fill removes the position; a rest that is still held stays
		// tracked, and protected.
		if s.hasPosition(symbol) {
			return
		}

		s.broadcaster.BroadcastBotActivity(&model.BotActivity{
			Timestamp: time.Now(),
			Activity:  "CLOSED",
			Symbol:    symbol,
			Message:   fmt.Sprintf("Position closed (sold %s on SELL signal)", symbol),
			Level:     "success",
		})
	}
}

func (s *BotServiceImpl) checkStopLossTakeProfit(ctx context.Context, orders *signalOrderBook, cfg input.SignalConfig) {
	s.runningMu.RLock()
	isRunning := s.isRunning
	manager := s.exchangeManager.Snapshot()
	client := s.tradingClient
	s.runningMu.RUnlock()

	if !isRunning {
		return
	}
	// The stops of what is held do not wait for lookups, except where a buy is
	// open: what it filled belongs to the average price.
	waiting := make(map[string]bool)
	for symbol := range orders.pending {
		waiting[symbol] = true
	}
	check := func(open bool) {
		s.runningMu.RLock()
		positions := make(map[string]positionInfo)
		for k, v := range s.positions {
			if waiting[k] == open {
				positions[k] = *v
			}
		}
		s.runningMu.RUnlock()
		s.checkAutoPositions(ctx, orders, cfg, positions, manager, client)
	}
	check(false)
	s.reconcileAutoOrders(ctx, orders, cfg, manager, client)
	check(true)
}

func (s *BotServiceImpl) checkAutoPositions(ctx context.Context, orders *signalOrderBook, cfg input.SignalConfig, positions map[string]positionInfo, manager *exchange.ExchangeManager, client *bitkub.Client) {
	for symbol, pos := range positions {
		if pos.entryPrice <= 0 {
			continue // cannot compute PnL against a zero/negative entry
		}
		ex := s.liveExchange(ctx, symbol, manager, client)
		if !sameKeys(ex, pos.provider, pos.proof) || pos.proof.ref == "" {
			if !s.confirmAccount(ctx, symbol, pos.provider, &pos.proof, ex) {
				continue
			}
			s.runningMu.Lock()
			if held := s.positions[symbol]; held != nil {
				held.proof = pos.proof
			}
			s.runningMu.Unlock()
		}
		price, err := fetchPriceFor(ctx, pos.exiting != "", manager, client, pos.provider, symbol)
		if err != nil {
			logger.Warn("Stop-loss check without a price", "symbol", symbol, "error", err)
			if pos.exiting == "" {
				continue
			}
			price = 0 // already triggered: a market exit needs no price
		}
		// Coins of a buy that is still open are not in this average yet;
		// reconcileAutoOrders has judged both together.
		if o := orders.pending[symbol]; o != nil && o.side == "BUY" && o.executedQty > 0 && pos.exiting == "" {
			continue
		}
		if noExitRules(pos.provider) {
			s.bitkubAutoExit(ctx, orders, symbol, pos.entryPrice, price, cfg)
			continue
		}
		rule := s.autoExitRule(ctx, orders, symbol, cfg.StopLossPct, cfg.TakeProfitPct)
		s.autoExitStep(ctx, orders, symbol, rule, price, ex)
	}
}

// fetchPrice returns the last traded price from whichever exchange client is
// configured. A non-positive price is treated as an error so no order is ever
// sized or placed against a zero quote.
func fetchPrice(ctx context.Context, manager *exchange.ExchangeManager, client *bitkub.Client, symbol string) (float64, error) {
	var price float64
	switch {
	case manager != nil:
		ticker, err := manager.GetTicker(ctx, symbol)
		if err != nil {
			return 0, err
		}
		if ticker != nil {
			price = ticker.LastPrice
		}
	case client != nil:
		ticker, err := client.GetTicker(symbol)
		if err != nil {
			return 0, err
		}
		if ticker != nil {
			price = ticker.LastPrice
		}
	default:
		return 0, fmt.Errorf("no exchange client configured")
	}
	if price <= 0 {
		return 0, fmt.Errorf("invalid price %.8f for %s", price, symbol)
	}
	return price, nil
}

// executeSignalTrade places one signal-driven order and reports whether an
// order of this side filled (see signalTradeStep).
func (s *BotServiceImpl) executeSignalTrade(ctx context.Context, orders *signalOrderBook, symbol string, side string, cfg input.SignalConfig) bool {
	// Determine quantity from risk config
	quantity := cfg.Quantity
	if quantity <= 0 {
		quantity = 0.001 // default minimum
	}

	s.runningMu.RLock()
	manager := s.exchangeManager.Snapshot()
	client := s.tradingClient
	if s.botMode != model.BotModeAuto {
		manager.SelectedOnly() // signal mode does not know where the coins are
	}
	s.runningMu.RUnlock()

	if manager == nil && client == nil {
		logger.Warn("No exchange client for signal trade")
		return false
	}

	// An auto SELL goes to the exchange the position is on, so price it there.
	provider := ""
	if side == "SELL" {
		provider = s.positionProvider(symbol)
	}
	currentPrice, err := fetchPriceOn(ctx, manager, client, provider, symbol)
	if err != nil {
		logger.Info("Error getting ticker for signal trade", "error", err)
		return false
	}

	// Never place an order after the bot was stopped while we were waiting
	// on the ticker.
	if ctx.Err() != nil {
		return false
	}

	ex := s.liveExchange(ctx, symbol, manager, client)
	return s.signalTradeStep(ctx, orders, symbol, side, quantity, currentPrice, ex)
}

// gridTradingLoop is the main grid trading loop. The gridBook is owned by
// this goroutine only, so it needs no locking.
func (s *BotServiceImpl) gridTradingLoop(ctx context.Context, grid gridParams, held storedState) {
	ticker := time.NewTicker(5 * time.Second)
	defer ticker.Stop()
	book := newGridBook(grid)
	book.resume(held, grid.gridLevels)
	defer func() {
		s.closeOrders(map[string]*gridPendingOrder{grid.symbol: book.pending})
		s.reportUnwatched(grid.symbol, book.position)
		_ = s.dropState(model.BotModeGrid, grid.symbol)
	}()

	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
			// Execute grid trading logic
			s.executeGridTrading(ctx, grid, book)
			_ = s.saveGrid(grid.symbol, book, book.pending) // logged, and made up for next time
		}
	}
}

// gridAction decides what the grid does at a price: "BUY" in the bottom grid
// band, "SELL" in the top band, "" (wait) otherwise or for invalid input.
func gridAction(grid gridParams, currentPrice float64) (string, float64) {
	if grid.gridLevels < 1 || grid.upperPrice <= grid.lowerPrice || currentPrice <= 0 {
		return "", 0
	}
	gridSize := (grid.upperPrice - grid.lowerPrice) / float64(grid.gridLevels)
	switch {
	case currentPrice <= grid.lowerPrice+gridSize:
		return "BUY", gridSize
	case currentPrice >= grid.upperPrice-gridSize:
		return "SELL", gridSize
	default:
		return "", gridSize
	}
}

// gridLevel returns the grid band index (0 = bottom) that a price falls in,
// clamped to [0, gridLevels-1].
func gridLevel(grid gridParams, price float64) int {
	if grid.gridLevels < 1 || grid.upperPrice <= grid.lowerPrice {
		return 0
	}
	gridSize := (grid.upperPrice - grid.lowerPrice) / float64(grid.gridLevels)
	level := int(math.Floor((price - grid.lowerPrice) / gridSize))
	if level < 0 {
		return 0
	}
	if level >= grid.gridLevels {
		return grid.gridLevels - 1
	}
	return level
}

// positionEpsilon absorbs float rounding when comparing base quantities.
const positionEpsilon = 1e-12

// gridBook is the per-run inventory and level state of the grid loop.
//
//   - Idempotent levels: a BUY is placed at most once per grid level. The level
//     stays "held" until a SELL releases it, so a price that sits in the buy
//     band no longer submits an order on every tick.
//   - Position cap: base inventory never exceeds maxPosition (default
//     quantity * gridLevels, i.e. one fill per level).
//   - Exposure cap: when Investment > 0, the quote notional of the inventory
//     (position * price) never exceeds it.
//   - No naked sells: a SELL needs at least one quantity of inventory bought
//     by this run.
type gridBook struct {
	position    float64
	heldLevels  map[int]bool
	maxPosition float64
	maxExposure float64
	// levelQuantity is the order size of one grid level.
	levelQuantity float64

	// pending is the order whose outcome is not final yet (accepted but not
	// filled, or unknown after a timeout). While it is set the grid places
	// no other order; see reconcileGridOrder.
	pending *gridPendingOrder

	// fees is how much of the position the exchange kept when it was bought;
	// an exit sells position - fees.
	fees float64
	// cost is what the position cost (cost/position = average buy price),
	// peak the highest price since it was opened, provider the exchange it
	// was bought on.
	cost     float64
	peak     float64
	provider string
	// proof and boughtAt are the last buy (see buyProof, balanceLag).
	proof    buyProof
	boughtAt time.Time
	// rule is the user's exit rule; ruleMissing is set while it has never
	// been read. exiting is the rule that triggered, stoppedBy the stop that
	// ended buying for this run (see exit_rules.go).
	rule        model.StopLossTakeProfit
	ruleRead    bool
	ruleMissing bool
	exiting     string
	stoppedBy   string
	exitRetryAt time.Time
	// lost are buys given up without an answer, see followLost.
	lost []*gridPendingOrder

	runID string
	seq   int
	now   func() time.Time
}

func newGridBook(grid gridParams) *gridBook {
	maxPosition := grid.maxPosition
	if maxPosition <= 0 {
		maxPosition = grid.quantity * float64(grid.gridLevels)
	}
	return &gridBook{
		heldLevels:    make(map[int]bool),
		maxPosition:   maxPosition,
		maxExposure:   grid.investment,
		levelQuantity: grid.quantity,
		runID:         strconv.FormatInt(time.Now().UnixNano(), 36),
		now:           time.Now,
	}
}

// check reports whether an order may be placed and, if not, why.
func (b *gridBook) check(side string, level int, quantity, price float64) (bool, string) {
	switch side {
	case "BUY":
		if b.ruleMissing {
			return false, "the stop-loss rule could not be read"
		}
		if b.heldLevels[level] {
			return false, fmt.Sprintf("level %d already filled", level)
		}
		if b.position+quantity > b.maxPosition+positionEpsilon {
			return false, fmt.Sprintf("position cap %.8f reached", b.maxPosition)
		}
		if b.maxExposure > 0 && (b.position+quantity)*price > b.maxExposure+positionEpsilon {
			return false, fmt.Sprintf("exposure cap %.2f reached", b.maxExposure)
		}
		return true, ""
	case "SELL":
		if b.position+positionEpsilon < quantity {
			return false, "no grid inventory to sell"
		}
		return true, ""
	default:
		return false, "unknown side"
	}
}

// record applies a confirmed fill to the book.
func (b *gridBook) record(side string, level int, quantity float64) {
	switch side {
	case "BUY":
		b.position += quantity
		b.heldLevels[level] = true
	case "SELL":
		b.reduce(quantity)
		// Release the lowest held level so the grid can buy it again. A partial
		// SELL fill does not free a level.
		if quantity+positionEpsilon < b.levelQuantity {
			return
		}
		lowest := -1
		for l := range b.heldLevels {
			if lowest == -1 || l < lowest {
				lowest = l
			}
		}
		if lowest >= 0 {
			delete(b.heldLevels, lowest)
		}
	}
}

// addCost adds a buy fill to the average price.
func (b *gridBook) addCost(quantity, price float64, provider string) {
	b.cost += quantity * price
	b.peak = math.Max(b.peak, price)
	b.provider = provider
}

// executeGridTrading fetches the price and runs one grid step.
func (s *BotServiceImpl) executeGridTrading(ctx context.Context, grid gridParams, book *gridBook) {
	s.runningMu.RLock()
	running := s.isRunning
	client := s.tradingClient
	manager := s.exchangeManager.Snapshot()
	s.runningMu.RUnlock()

	if !running || ctx.Err() != nil || grid.symbol == "" {
		return
	}
	if client == nil && manager == nil {
		logger.Warn("No exchange client configured for grid trading")
		return
	}

	ex := s.liveExchange(ctx, grid.symbol, manager, client)
	if proof := book.heldProof(); proof != nil && !s.confirmAccount(ctx, grid.symbol, book.holdingProvider(), proof, ex) {
		s.followLostGrid(ctx, grid, book, ex) // one that is open is cancelled all the same
		return
	}
	s.refreshExitRule(ctx, grid.symbol, book)
	// With nothing held or open, a late fill may be the very buy the grid would send
	// now: look first, and before the price is read, as a lookup can take seconds.
	// Otherwise the exit rule of what is held goes first. (An exit that is done
	// is cleared by gridStep: it is not for a late fill.)
	held, _ := book.held()
	first := held <= positionEpsilon && book.pending == nil && book.exiting == ""
	if first {
		s.followLostGrid(ctx, grid, book, ex)
	}
	currentPrice, err := fetchPriceFor(ctx, book.exiting != "", manager, client, book.holdingProvider(), grid.symbol)
	if err != nil {
		logger.Info("Error getting ticker", "error", err)
		if book.pending == nil && book.exiting == "" && len(book.lost) == 0 {
			return
		}
		// An open order is still looked up and cancelled, and an exit that
		// already triggered still sells (at market); price 0 triggers nothing
		// and places nothing else.
		currentPrice = 0
	}

	before, _ := book.held()
	s.gridStep(ctx, grid, book, currentPrice, ex)
	if !first {
		s.followLostGrid(ctx, grid, book, ex)
	}
	if held, _ := book.held(); held > before+positionEpsilon && ctx.Err() == nil {
		// currentPrice is from before that buy filled: judge it by a new one.
		if price, err := fetchPriceOn(ctx, manager, client, book.holdingProvider(), grid.symbol); err == nil {
			s.watchExit(grid.symbol, book, price)
		}
	}
}

// PortfolioServiceImpl implements the PortfolioService interface
type PortfolioServiceImpl struct {
	portfolioRepo repository.PortfolioRepository
}

func NewPortfolioService(portfolioRepo repository.PortfolioRepository) input.PortfolioHandler {
	return &PortfolioServiceImpl{
		portfolioRepo: portfolioRepo,
	}
}

// GetPortfolio retrieves the entire portfolio
func (s *PortfolioServiceImpl) GetPortfolio(ctx context.Context) ([]*model.Portfolio, error) {
	return s.portfolioRepo.GetAll(ctx)
}

// GetPortfolioBySymbol retrieves portfolio for a specific symbol
func (s *PortfolioServiceImpl) GetPortfolioBySymbol(ctx context.Context, symbol model.TradeSymbol) (*model.Portfolio, error) {
	return s.portfolioRepo.Get(ctx, symbol)
}

// UpdatePortfolioAfterTrade updates portfolio after a trade is executed
func (s *PortfolioServiceImpl) UpdatePortfolioAfterTrade(ctx context.Context, trade *model.TradeHistory) error {
	portfolio, err := s.portfolioRepo.Get(ctx, trade.Symbol)
	if err != nil {
		// Create new portfolio if not exists
		portfolio = &model.Portfolio{
			Symbol: trade.Symbol,
		}
	}

	if trade.Side == model.SideBuy {
		// Update balance and average buy price
		totalCost := portfolio.Balance*portfolio.AvgBuyPrice + trade.Total
		portfolio.Balance += trade.Quantity
		if portfolio.Balance > 0 {
			portfolio.AvgBuyPrice = totalCost / portfolio.Balance
		}
	} else {
		// Sell
		portfolio.Balance -= trade.Quantity
	}

	portfolio.UpdatedAt = time.Now()
	return s.portfolioRepo.Update(ctx, portfolio)
}

// TradeHistoryServiceImpl implements the TradeHistoryService interface
type TradeHistoryServiceImpl struct {
	tradeHistoryRepo repository.TradeHistoryRepository
}

// NewTradeHistoryService creates a new trade history service
func NewTradeHistoryService(tradeHistoryRepo repository.TradeHistoryRepository) input.TradeHistoryHandler {
	return &TradeHistoryServiceImpl{
		tradeHistoryRepo: tradeHistoryRepo,
	}
}

// GetTradeHistory retrieves trade history
func (s *TradeHistoryServiceImpl) GetTradeHistory(ctx context.Context, limit int) ([]*model.TradeHistory, error) {
	return s.tradeHistoryRepo.GetAll(ctx, limit)
}

// GetTradeHistoryBySymbol retrieves trade history for a specific symbol
func (s *TradeHistoryServiceImpl) GetTradeHistoryBySymbol(ctx context.Context, symbol model.TradeSymbol, limit int) ([]*model.TradeHistory, error) {
	return s.tradeHistoryRepo.GetBySymbol(ctx, symbol, limit)
}
