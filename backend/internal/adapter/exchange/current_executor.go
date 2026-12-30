package exchange

import (
	"context"
	"errors"

	"trading-bot-system/backend/internal/config"
	"trading-bot-system/backend/internal/domain/model"
)

var errNoOrderKeys = errors.New("no exchange keys configured for orders")

// CurrentKeysExecutor places the orders of /api/orders with the keys the manager holds
// now: Binance, else Binance TH. Removed keys stop working at once.
type CurrentKeysExecutor struct{ manager *ExchangeManager }

// NewCurrentKeysExecutor creates an executor on the manager's keys.
func NewCurrentKeysExecutor(m *ExchangeManager) *CurrentKeysExecutor {
	return &CurrentKeysExecutor{manager: m}
}

func (e *CurrentKeysExecutor) current() (*BinanceOrderExecutor, error) {
	m := e.manager
	m.mu.RLock()
	defer m.mu.RUnlock()
	if key := m.apiKeys[string(config.ExchangeBinance)]; key != nil && key.Enabled && m.binanceExecutor != nil {
		return m.binanceExecutor, nil
	}
	if key := m.apiKeys[string(config.ExchangeBinanceTH)]; key != nil && key.Enabled && key.APIKey != "" {
		return NewBinanceOrderExecutorWithBaseURL(key.APIKey, key.APISecret, "https://api.binance.th"), nil
	}
	return nil, errNoOrderKeys
}

// PlaceOrder implements output.OrderExecutor.
func (e *CurrentKeysExecutor) PlaceOrder(ctx context.Context, order *model.Order) (*model.Order, error) {
	x, err := e.current()
	if err != nil {
		return nil, err
	}
	return x.PlaceOrder(ctx, order)
}

// CancelOrder implements output.OrderExecutor.
func (e *CurrentKeysExecutor) CancelOrder(ctx context.Context, orderID string, symbol model.TradeSymbol) error {
	x, err := e.current()
	if err != nil {
		return err
	}
	return x.CancelOrder(ctx, orderID, symbol)
}

// GetOrderStatus implements output.OrderExecutor.
func (e *CurrentKeysExecutor) GetOrderStatus(ctx context.Context, orderID string, symbol model.TradeSymbol) (*model.Order, error) {
	x, err := e.current()
	if err != nil {
		return nil, err
	}
	return x.GetOrderStatus(ctx, orderID, symbol)
}
