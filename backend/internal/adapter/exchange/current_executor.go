package exchange

import (
	"context"
	"errors"
	"fmt"

	"trading-bot-system/backend/internal/config"
	"trading-bot-system/backend/internal/domain/model"
)

var (
	errNoOrderKeys  = errors.New("no exchange keys for the market chosen at the start: add them, or restart to use another market")
	errOtherNetwork = errors.New("the new keys are for another network (testnet or live): restart to use them")
)

// CurrentKeysExecutor places the orders of /api/orders with the keys the manager holds
// now, so removed keys stop working at once. The market is chosen once, at the start
// (Binance, else Binance TH), and so is testnet or live: a request does not name either,
// so a change of keys must never send the next order to another market.
type CurrentKeysExecutor struct {
	manager  *ExchangeManager
	provider config.ExchangeProvider // empty: no keys at the start
	testnet  bool
}

// NewCurrentKeysExecutor creates an executor on the market the manager has keys for now.
func NewCurrentKeysExecutor(m *ExchangeManager) *CurrentKeysExecutor {
	m.mu.RLock()
	defer m.mu.RUnlock()
	for _, p := range []config.ExchangeProvider{config.ExchangeBinance, config.ExchangeBinanceTH} {
		if key := m.apiKeys[string(p)]; key != nil && key.Enabled {
			return &CurrentKeysExecutor{manager: m, provider: p, testnet: key.UseTestnet}
		}
	}
	return &CurrentKeysExecutor{manager: m}
}

func (e *CurrentKeysExecutor) current() (*BinanceOrderExecutor, error) {
	m := e.manager
	m.mu.RLock()
	defer m.mu.RUnlock()
	key := m.apiKeys[string(e.provider)]
	if key == nil || !key.Enabled {
		return nil, errNoOrderKeys
	}
	if e.provider == config.ExchangeBinanceTH {
		return NewBinanceOrderExecutorWithBaseURL(key.APIKey, key.APISecret, "https://api.binance.th"), nil
	}
	if key.UseTestnet != e.testnet {
		return nil, errOtherNetwork
	}
	if m.binanceExecutor == nil {
		return nil, errNoOrderKeys
	}
	return m.binanceExecutor, nil
}

// PlaceOrder implements output.OrderExecutor.
func (e *CurrentKeysExecutor) PlaceOrder(ctx context.Context, order *model.Order) (*model.Order, error) {
	m := e.manager
	m.sending.RLock()
	defer m.sending.RUnlock()
	if m.paused {
		return nil, fmt.Errorf("%w: they are being changed", ErrOtherKeys) // not sent
	}
	x, err := e.current()
	if err != nil {
		return nil, err
	}
	placed, err := x.PlaceOrder(ctx, order)
	m.noteSent(e.provider, err)
	return placed, err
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
