package exchange

import (
	"context"
	"testing"

	"trading-bot-system/backend/internal/config"
)

// Removed keys must stop working at once, not at the next restart.
func TestDeleteExchangeDropsEveryClientOfTheProvider(t *testing.T) {
	providers := []config.ExchangeProvider{config.ExchangeBinance, config.ExchangeBinanceTH, config.ExchangeBitkub}
	keys := map[string]*config.ExchangeAPIKey{}
	for _, p := range providers {
		keys[string(p)] = &config.ExchangeAPIKey{APIKey: "k", APISecret: "s", UseTestnet: true, Enabled: true}
	}
	m := NewExchangeManager(&config.ExchangeConfig{Provider: config.ExchangeBinance, APIKeys: keys}, nil)
	if m.binance() == nil || m.executor() == nil || m.binanceTH() == nil || m.bitkub() == nil {
		t.Fatal("a client is missing before the keys are removed")
	}
	orders := NewCurrentKeysExecutor(m)
	if x, err := orders.current(); err != nil || x != m.executor() {
		t.Fatalf("/api/orders does not use the manager's Binance keys: %v", err)
	}
	binance := m.apiKeys[string(config.ExchangeBinance)]
	binance.UseTestnet = false
	if _, err := orders.current(); err == nil {
		t.Fatal("orders moved from testnet to live when the keys changed")
	}
	binance.UseTestnet = true
	m.dropClients(string(config.ExchangeBinance))
	if _, err := orders.current(); err == nil {
		t.Fatal("orders moved to Binance TH when the Binance testnet keys were removed")
	}
	for _, p := range providers {
		// These came with the server's settings, so the page must be told that they load again.
		if err := m.DeleteExchange(string(p)); err == nil {
			t.Errorf("%s: no warning that the keys come back after a restart", p)
		}
	}
	if m.binance() != nil || m.executor() != nil || m.binanceTH() != nil || m.bitkub() != nil {
		t.Fatal("a client still holds the removed keys")
	}
	if _, err := orders.current(); err == nil {
		t.Error("/api/orders still has keys to place orders with")
	}
	for _, p := range providers {
		if _, err := m.PlaceOrderOn(context.Background(), p, "BTCTHB", "BUY", 1, 1); err == nil {
			t.Errorf("%s: an order went through without keys", p)
		}
	}
}
