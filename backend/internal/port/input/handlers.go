package input

import (
	"context"
	"errors"

	"trading-bot-system/backend/internal/domain/model"
)

// OrderHandler defines the interface for handling order-related requests
type OrderHandler interface {
	CreateOrder(ctx context.Context, req *model.OrderRequest) (*model.OrderResponse, error)
	CancelOrder(ctx context.Context, orderID string) error
	GetOrder(ctx context.Context, orderID string) (*model.Order, error)
	GetAllOrders(ctx context.Context) ([]*model.Order, error)
	GetOpenOrders(ctx context.Context) ([]*model.Order, error)
}

// MarketDataHandler defines the interface for handling market data requests
type MarketDataHandler interface {
	GetLatestPrice(ctx context.Context, symbol model.TradeSymbol) (*model.MarketData, error)
	GetPriceHistory(ctx context.Context, symbol model.TradeSymbol) ([]*model.MarketData, error)
	Subscribe(ctx context.Context, symbol model.TradeSymbol) (<-chan *model.MarketData, error)
	Unsubscribe(ctx context.Context, symbol model.TradeSymbol) error
	StartStreaming(ctx context.Context, symbol model.TradeSymbol) error
	StopStreaming(ctx context.Context, symbol model.TradeSymbol) error
	Shutdown()
}

// PortfolioHandler defines the interface for handling portfolio requests
type PortfolioHandler interface {
	GetPortfolio(ctx context.Context) ([]*model.Portfolio, error)
}

// BotStartParams contains parameters for starting a trading bot
type BotStartParams struct {
	Symbol       string
	Quantity     float64
	GridLevels   int
	LowerPrice   float64
	UpperPrice   float64
	Investment   float64
	BotMode      string       // "GRID", "SIGNAL", "AUTO"
	SignalConfig SignalConfig // configuration for SIGNAL/AUTO modes
	// StartedBy is the user whose stop-loss/take-profit rules apply to the run.
	StartedBy string
	// CheckedOrders are the client order IDs of orders an earlier run left (see
	// OrdersLeftError) that the user checked on the exchange; the run starts
	// without them.
	CheckedOrders []string
}

// OrdersLeftError is returned by BotHandler.Start while orders of an earlier run
// may still be open: the new run would neither know nor protect what they buy.
type OrdersLeftError struct {
	Orders []model.UnresolvedOrder
	Detail string
}

func (e *OrdersLeftError) Error() string {
	return "an earlier run left an order that may still be open, or coins this run would not watch; try again in a minute, start the earlier bot on that symbol to go on with its coins, or check both on the exchange and confirm that: " + e.Detail
}

// ErrOrderOpen is returned by BotHandler.Start while the exchange reports an
// order of an earlier run as open and does not cancel it.
var ErrOrderOpen = errors.New("an order of an earlier run is open on the exchange and could not be cancelled; cancel it there, then start again")

// ErrOrderUnread is returned by BotHandler.Start while an order the exchange once
// had cannot be looked up.
var ErrOrderUnread = errors.New("the exchange cannot be asked about an order of an earlier run now; try again when it answers, with the exchange keys that run used, or stop the bot to let go of its coins")

// ErrOrderPart is returned by BotHandler.AnswerOrder for a part that cannot be.
var ErrOrderPart = errors.New("the part that filled must be above zero and at most the order's quantity")

// ErrOrderNotAsked is returned by BotHandler.AnswerOrder for any other order.
var ErrOrderNotAsked = errors.New("the bot does not wait for an answer about this order with the exchange keys in use")

// ErrLateFills is returned once by BotHandler.Start when an order of an earlier
// run turned out to have filled.
var ErrLateFills = errors.New("an order of an earlier run went through and no stop-loss watches it; decide about those coins, then start again")

// SignalConfig holds configuration for signal-driven and auto bot modes
type SignalConfig struct {
	Symbol         string  `json:"symbol"`           // trading symbol (default BTCUSDT)
	RiskLevel      string  `json:"risk_level"`       // "conservative", "moderate", "aggressive"
	MaxPositionPct float64 `json:"max_position_pct"` // max portfolio allocation per trade (0.0-1.0)
	StopLossPct    float64 `json:"stop_loss_pct"`    // stop-loss percentage
	TakeProfitPct  float64 `json:"take_profit_pct"`  // take-profit percentage
	MinStrength    float64 `json:"min_strength"`     // minimum signal strength (0.0-1.0)
	Quantity       float64 `json:"quantity"`         // trade quantity per signal
}

// ErrBotNotRunning is returned by BotHandler.Stop when no bot loop is
// running. Callers that only need the bot stopped (the strategy kill switch)
// treat it as success.
var ErrBotNotRunning = errors.New("bot is not running")

// BotHandler defines the interface for handling bot control requests
type BotHandler interface {
	Start(ctx context.Context, params *BotStartParams) error
	Stop(ctx context.Context) error
	// AnswerOrder takes the user's word on one of BotStatus.UnsureOrders. part is
	// how much of it filled when that was not all, else 0.
	AnswerOrder(clientOrderID string, filled bool, part float64) error
	GetStatus(ctx context.Context) (*model.BotStatus, error)
}

// TradeHistoryHandler defines the interface for handling trade history requests
type TradeHistoryHandler interface {
	GetTradeHistory(ctx context.Context, limit int) ([]*model.TradeHistory, error)
	GetTradeHistoryBySymbol(ctx context.Context, symbol model.TradeSymbol, limit int) ([]*model.TradeHistory, error)
}
