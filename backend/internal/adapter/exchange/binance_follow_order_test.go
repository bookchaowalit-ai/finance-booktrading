package exchange

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"sync/atomic"
	"testing"

	"trading-bot-system/backend/internal/config"
)

// RealGrid follows an order by the number in the placement answer. Without it,
// or without a status lookup, an order still open would be taken for gone.
func TestBinancePlacedOrderCanBeFollowed(t *testing.T) {
	var cancelled atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPost && r.URL.Query().Get("orderId") != "7" {
			t.Errorf("unexpected request: %s %s", r.Method, r.URL)
		}
		if r.Method == http.MethodDelete {
			cancelled.Add(1)
		}
		_, _ = w.Write([]byte(`{"symbol":"BTCUSDT","orderId":7,"price":"10","origQty":"2","executedQty":"0","status":"NEW","side":"BUY"}`))
	}))
	defer server.Close()
	m := &ExchangeManager{binanceExecutor: NewBinanceOrderExecutorWithBaseURL("dummy", "dummy", server.URL)}

	placed, err := m.PlaceOrderOn(context.Background(), config.ExchangeBinance, "BTCUSDT", "BUY", 2, 10)
	if err != nil {
		t.Fatal(err)
	}
	var answer struct {
		OrderID int64 `json:"orderId"`
	}
	raw, _ := json.Marshal(placed)
	if err := json.Unmarshal(raw, &answer); err != nil || answer.OrderID != 7 {
		t.Fatalf("placement answer carries no orderId: %s %v", raw, err)
	}
	order, err := m.GetOrderStatusOn(context.Background(), config.ExchangeBinance, "BTCUSDT", answer.OrderID)
	if err != nil || order.Status != "NEW" {
		t.Fatalf("status lookup: %+v %v", order, err)
	}
	if err := m.CancelOrderOn(context.Background(), config.ExchangeBinance, "BTCUSDT", answer.OrderID); err != nil || cancelled.Load() != 1 {
		t.Fatalf("cancel: %d %v", cancelled.Load(), err)
	}
	if err := m.DeleteExchange("binance"); err != nil {
		t.Fatal(err)
	}
	if _, err := m.GetOrderStatusOn(context.Background(), config.ExchangeBinance, "BTCUSDT", answer.OrderID); err == nil {
		t.Error("removed credentials must not be usable any more")
	}
}
