package exchange

import (
	"context"
	"net/http"
	"net/http/httptest"
	"sync/atomic"
	"testing"
)

func TestBinanceOpenOrders(t *testing.T) {
	const open = `[{"symbol":"BTCUSDT","orderId":7,"price":"10","origQty":"2","executedQty":"1","status":"PARTIALLY_FILLED","side":"BUY","time":1700000000000}]`
	var refuse atomic.Bool
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		q := r.URL.Query()
		if r.Method != http.MethodGet || r.URL.Path != "/api/v3/openOrders" || q.Get("symbol") != "BTCUSDT" || q.Get("signature") == "" || r.Header.Get("X-MBX-APIKEY") == "" {
			t.Errorf("unexpected request: %s %s", r.Method, r.URL)
		}
		if refuse.Load() {
			w.WriteHeader(http.StatusUnauthorized)
			_, _ = w.Write([]byte(`{"code":-2015,"msg":"Invalid API-key"}`))
			return
		}
		_, _ = w.Write([]byte(open))
	}))
	defer server.Close()
	executor := NewBinanceOrderExecutor("dummy", "dummy", true)
	executor.baseURL = server.URL

	orders, err := executor.GetOpenOrders(context.Background(), "BTCUSDT")
	if err != nil || len(orders) != 1 || orders[0].OrderID != 7 || orders[0].ExecutedQty != "1" || orders[0].Time != 1700000000000 {
		t.Fatalf("got %+v %v", orders, err)
	}
	refuse.Store(true)
	if orders, err := executor.GetOpenOrders(context.Background(), "BTCUSDT"); err == nil {
		t.Errorf("a refused request must not look like no orders: %v", orders)
	}
}
