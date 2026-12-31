package model

import "time"

// TradeSymbol represents a trading pair
type TradeSymbol string

const (
	BTCUSDT TradeSymbol = "BTCUSDT"
	ETHUSDT TradeSymbol = "ETHUSDT"
	BTCTHB  TradeSymbol = "BTCTHB"
	ETHTHB  TradeSymbol = "ETHTHB"
)

// OrderSide represents buy or sell
type OrderSide string

const (
	SideBuy  OrderSide = "BUY"
	SideSell OrderSide = "SELL"
)

// OrderType represents the type of order
type OrderType string

const (
	OrderTypeMarket OrderType = "MARKET"
	OrderTypeLimit  OrderType = "LIMIT"
)

// Order represents a trading order
type Order struct {
	ID        string      `json:"id"`
	Symbol    TradeSymbol `json:"symbol"`
	Side      OrderSide   `json:"side"`
	Type      OrderType   `json:"type"`
	Quantity  float64     `json:"quantity"`
	Price     float64     `json:"price,omitempty"`
	Status    OrderStatus `json:"status"`
	CreatedAt time.Time   `json:"created_at"`
	UpdatedAt time.Time   `json:"updated_at"`
	// BaseFee is how much of a filled buy the exchange kept as its fee.
	BaseFee float64 `json:"-"`
}

// OrderStatus represents the status of an order
type OrderStatus string

const (
	OrderStatusPending   OrderStatus = "PENDING"
	OrderStatusFilled    OrderStatus = "FILLED"
	OrderStatusCancelled OrderStatus = "CANCELLED"
	OrderStatusRejected  OrderStatus = "REJECTED"
)

// MarketData represents real-time market data
type MarketData struct {
	Symbol    TradeSymbol `json:"symbol"`
	Price     float64     `json:"price"`
	Volume    float64     `json:"volume"`
	Timestamp time.Time   `json:"timestamp"`
}

// Portfolio represents user's trading portfolio
type Portfolio struct {
	Symbol      TradeSymbol `json:"symbol"`
	Balance     float64     `json:"balance"`
	Locked      float64     `json:"locked"`
	AvgBuyPrice float64     `json:"avg_buy_price"`
	UpdatedAt   time.Time   `json:"updated_at"`
}

// TradeHistory represents a completed trade
type TradeHistory struct {
	ID         string      `json:"id"`
	Symbol     TradeSymbol `json:"symbol"`
	Side       OrderSide   `json:"side"`
	Quantity   float64     `json:"quantity"`
	Price      float64     `json:"price"`
	Total      float64     `json:"total"`
	Fee        float64     `json:"fee"`
	ExecutedAt time.Time   `json:"executed_at"`
}

// BotStatus represents the trading bot status
type BotStatus struct {
	IsActive    bool       `json:"is_active"`
	StartedAt   *time.Time `json:"started_at,omitempty"`
	StoppedAt   *time.Time `json:"stopped_at,omitempty"`
	TotalTrades int        `json:"total_trades"`
	TotalProfit float64    `json:"total_profit"`
	BotMode     BotMode    `json:"bot_mode,omitempty"`
	// Symbol is the symbol the running grid/auto loop trades; the strategy
	// kill switch drains its open orders too.
	Symbol string `json:"symbol,omitempty"`
	// Symbols lists every symbol any run traded since the backend started,
	// so a kill (or retry) drains all of them.
	Symbols []string `json:"symbols,omitempty"`
	// UnresolvedOrders are submissions whose outcome the exchange has not
	// confirmed yet; while any is listed the kill switch is not contained.
	UnresolvedOrders []UnresolvedOrder `json:"unresolved_orders,omitempty"`
	// UnsureOrders are orders the running bot waits for the user's word on.
	UnsureOrders []UnsureOrder `json:"unsure_orders,omitempty"`
	// HeldCoins is what the bot bought and still protects. The strategy bots
	// trade the same account and leave these coins alone. HeldUnknown: the list
	// could not be read.
	HeldCoins   []HeldCoins `json:"held_coins,omitempty"`
	HeldUnknown bool        `json:"held_unknown,omitempty"`
	// Exchange is the current provider; the kill switch can only list and
	// cancel orders there. TradedExchanges lists every provider a recorded
	// symbol was traded on, so orders left on another one are not missed.
	Exchange        string   `json:"exchange,omitempty"`
	TradedExchanges []string `json:"traded_exchanges,omitempty"`
	// RunSeq counts runs started since the backend started; the kill switch
	// compares it across its drain to catch a run that started and stopped.
	RunSeq uint64 `json:"run_seq"`
}

// HeldCoins is how much of a symbol on the account is the bot's. Buying is what an
// open buy may still add. Selling is the part an open sell has locked, unless the
// exchange has ended that order already.
type HeldCoins struct {
	Symbol   string  `json:"symbol"`
	Exchange string  `json:"exchange,omitempty"`
	Keys     string  `json:"keys,omitempty"` // tag of the keys they were bought with, "" when not known
	Quantity float64 `json:"quantity"`
	Buying   float64 `json:"buying,omitempty"`
	Selling  float64 `json:"selling,omitempty"`
}

// UnsureOrder is an order that got no answer and that the exchange does not show.
type UnsureOrder struct {
	Symbol        string    `json:"symbol"`
	Side          string    `json:"side"`
	ClientOrderID string    `json:"client_order_id"`
	Exchange      string    `json:"exchange"`
	Quantity      float64   `json:"quantity"`
	SubmittedAt   time.Time `json:"submitted_at"`
}

// TradedSymbol is a symbol the bot traded and the exchange it traded it on.
type TradedSymbol struct {
	Symbol   string
	Exchange string
}

// StoredPosition is what a run of the bot in one mode holds of a symbol; State is
// the bot's own JSON.
type StoredPosition struct {
	Mode   string
	Symbol string
	State  []byte
}

// UnresolvedOrder is an order submission with an unknown outcome.
type UnresolvedOrder struct {
	Symbol        string    `json:"symbol"`
	ClientOrderID string    `json:"client_order_id"`
	Exchange      string    `json:"exchange,omitempty"`
	SubmittedAt   time.Time `json:"submitted_at"`
	// CancelUnsure: a cancel got no clear answer, so a later "not found" does
	// not prove that the order never existed.
	CancelUnsure bool `json:"-"`
	// Sale: only the user can say that it did not go through.
	Sale bool `json:"-"`
	// Ref is the exchange's own ID of the order (exchange.OrderRef), "" when not known.
	Ref string `json:"-"`
}

// OrderRequest represents an incoming order request
type OrderRequest struct {
	Symbol   TradeSymbol `json:"symbol"`
	Side     OrderSide   `json:"side"`
	Quantity float64     `json:"quantity"`
	Price    float64     `json:"price,omitempty"`
}

// OrderResponse represents the response after creating an order
type OrderResponse struct {
	OrderID   string      `json:"order_id"`
	Symbol    TradeSymbol `json:"symbol"`
	Side      OrderSide   `json:"side"`
	Quantity  float64     `json:"quantity"`
	Status    OrderStatus `json:"status"`
	CreatedAt time.Time   `json:"created_at"`
}

// TradeNotification represents a real-time trade execution notification
type TradeNotification struct {
	ID        string      `json:"id"`
	Symbol    TradeSymbol `json:"symbol"`
	Side      OrderSide   `json:"side"`
	Quantity  float64     `json:"quantity"`
	Price     float64     `json:"price"`
	Total     float64     `json:"total"`
	Type      string      `json:"type"` // "GRID_BUY", "GRID_SELL", "SIGNAL_BUY", "SIGNAL_SELL"
	Timestamp time.Time   `json:"timestamp"`
	Message   string      `json:"message"`
}

// BotActivity represents a real-time bot activity update
type BotActivity struct {
	Timestamp time.Time `json:"timestamp"`
	Activity  string    `json:"activity"` // "SCANNING", "ANALYZING", "WAITING", "PLACING_ORDER", "ERROR"
	Symbol    string    `json:"symbol,omitempty"`
	Message   string    `json:"message"`
	Level     string    `json:"level"` // "info", "success", "warning", "error"
}

// BotMode represents the current bot operating mode
type BotMode string

const (
	BotModeGrid   BotMode = "GRID"
	BotModeSignal BotMode = "SIGNAL"
	BotModeAuto   BotMode = "AUTO"
)
