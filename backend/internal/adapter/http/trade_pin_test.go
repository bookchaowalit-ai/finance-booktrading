package http

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"trading-bot-system/backend/internal/adapter/exchange"
	"trading-bot-system/backend/internal/config"
)

// No API keys: every provider answers with its own "not available" error,
// which shows which provider a request reached.
func pinTestHandler() *TradeHandler {
	m := exchange.NewExchangeManager(&config.ExchangeConfig{Provider: config.ExchangeBinanceTH, APIKeys: map[string]*config.ExchangeAPIKey{}}, nil)
	h := NewTradeHandler(m, nil)
	// Every market exists: no ticker request leaves the test.
	h.marketExists = func(context.Context, config.ExchangeProvider, string) error { return nil }
	return h
}

func errorOf(t *testing.T, rec *httptest.ResponseRecorder) string {
	t.Helper()
	var body map[string]string
	_ = json.Unmarshal(rec.Body.Bytes(), &body)
	return body["error"]
}

// A request naming an exchange reaches that exchange, not the current one.
func TestTradeRequestsGoToTheNamedExchange(t *testing.T) {
	h := pinTestHandler()

	rec := httptest.NewRecorder()
	h.GetOpenOrders(rec, httptest.NewRequest(http.MethodGet, "/api/trade/open-orders?symbol=BTCUSDT&exchange=binance", nil))
	if !strings.Contains(errorOf(t, rec), "Binance open orders") {
		t.Fatalf("open orders went elsewhere: %d %s", rec.Code, rec.Body)
	}

	rec = httptest.NewRecorder()
	h.GetOrderStatus(rec, httptest.NewRequest(http.MethodGet, "/api/trade/order-status?symbol=BTCUSDT&orderId=5&exchange=binance", nil))
	if !strings.Contains(errorOf(t, rec), "exchange: binance") {
		t.Fatalf("order status went elsewhere: %d %s", rec.Code, rec.Body)
	}

	rec = httptest.NewRecorder()
	h.CancelOrder(rec, httptest.NewRequest(http.MethodPost, "/api/trade/cancel-order", strings.NewReader(`{"symbol":"BTCUSDT","orderId":5,"exchange":"binance"}`)))
	if !strings.Contains(errorOf(t, rec), "exchange: binance") {
		t.Fatalf("cancel went elsewhere: %d %s", rec.Code, rec.Body)
	}

	// Without a name: the current provider, as before.
	rec = httptest.NewRecorder()
	h.GetOpenOrders(rec, httptest.NewRequest(http.MethodGet, "/api/trade/open-orders?symbol=BTCTHB", nil))
	if !strings.Contains(errorOf(t, rec), "Binance TH") {
		t.Fatalf("unnamed request: %d %s", rec.Code, rec.Body)
	}
}

func TestTradeRequestRejectsUnknownExchange(t *testing.T) {
	rec := httptest.NewRecorder()
	pinTestHandler().GetOpenOrders(rec, httptest.NewRequest(http.MethodGet, "/api/trade/open-orders?symbol=BTCTHB&exchange=nope", nil))
	if rec.Code != http.StatusBadRequest {
		t.Fatalf("got %d", rec.Code)
	}
}

// Trade-API orders (the strategy's grid) record their symbol and exchange
// before they are sent, so the kill switch sees every exchange used.
func TestPlaceOrderRecordsItsExchangeFirst(t *testing.T) {
	h := pinTestHandler()
	var recorded []string
	h.SetTradedSymbolRecorder(func(ctx context.Context, symbol, exchange string) error {
		recorded = append(recorded, symbol+"@"+exchange)
		return nil
	})
	rec := httptest.NewRecorder()
	h.PlaceOrder(rec, httptest.NewRequest(http.MethodPost, "/api/trade/order", strings.NewReader(`{"symbol":"BTCUSDT","side":"BUY","quantity":1,"price":100}`)))
	if len(recorded) != 1 || recorded[0] != "BTCUSDT@binance_th" {
		t.Fatalf("recorded %v", recorded)
	}
}

// No record, no order, and a definite (non-5xx) refusal.
func TestPlaceOrderRefusedWhenNotRecorded(t *testing.T) {
	h := pinTestHandler()
	h.SetTradedSymbolRecorder(func(context.Context, string, string) error { return errors.New("db down") })
	rec := httptest.NewRecorder()
	h.PlaceOrder(rec, httptest.NewRequest(http.MethodPost, "/api/trade/order", strings.NewReader(`{"symbol":"BTCUSDT","side":"BUY","quantity":1,"price":100}`)))
	if rec.Code != http.StatusConflict {
		t.Fatalf("got %d %s", rec.Code, rec.Body)
	}
}

// A market the exchange does not list is refused before it is recorded: the
// kill switch drains every recorded symbol, and an unlistable one would keep
// every later kill uncontained although no order was placed.
func TestPlaceOrderRefusesUnknownMarketBeforeRecording(t *testing.T) {
	h := pinTestHandler()
	var checked []string
	h.marketExists = func(_ context.Context, provider config.ExchangeProvider, symbol string) error {
		checked = append(checked, symbol+"@"+string(provider))
		return errors.New("invalid symbol")
	}
	recorded := 0
	h.SetTradedSymbolRecorder(func(context.Context, string, string) error { recorded++; return nil })
	rec := httptest.NewRecorder()
	h.PlaceOrder(rec, httptest.NewRequest(http.MethodPost, "/api/trade/order", strings.NewReader(`{"symbol":"NOPETHB","side":"BUY","quantity":1,"price":100}`)))
	if rec.Code != http.StatusBadRequest {
		t.Fatalf("got %d %s", rec.Code, rec.Body)
	}
	if recorded != 0 {
		t.Fatalf("unknown market recorded %d times", recorded)
	}
	if len(checked) != 1 || checked[0] != "NOPETHB@binance_th" {
		t.Fatalf("checked %v", checked)
	}
}

// A market seen once is not looked up again for every order.
func TestPlaceOrderChecksEachMarketOnce(t *testing.T) {
	h := pinTestHandler()
	checks := 0
	h.marketExists = func(context.Context, config.ExchangeProvider, string) error { checks++; return nil }
	h.SetTradedSymbolRecorder(func(context.Context, string, string) error { return nil })
	for i := 0; i < 2; i++ {
		h.PlaceOrder(httptest.NewRecorder(), httptest.NewRequest(http.MethodPost, "/api/trade/order", strings.NewReader(`{"symbol":"BTCTHB","side":"BUY","quantity":1,"price":100}`)))
	}
	if checks != 1 {
		t.Fatalf("checked %d times", checks)
	}
}

// Binance Global answers an unknown symbol with an error body that parses to
// an empty ticker and no error, so the ticker itself must name the market.
func TestListedMarketNeedsAMatchingPricedTicker(t *testing.T) {
	cases := []struct {
		name   string
		ticker *exchange.TickerInfo
		err    error
		ok     bool
	}{
		{"listed", &exchange.TickerInfo{Symbol: "BTCUSDT", LastPrice: 100}, nil, true},
		{"error body", &exchange.TickerInfo{}, nil, false},
		{"other symbol", &exchange.TickerInfo{Symbol: "ETHUSDT", LastPrice: 100}, nil, false},
		{"no price", &exchange.TickerInfo{Symbol: "BTCUSDT"}, nil, false},
		{"nil", nil, nil, false},
		{"error", nil, errors.New("down"), false},
	}
	for _, c := range cases {
		if got := listedMarket("BTCUSDT", c.ticker, c.err) == nil; got != c.ok {
			t.Errorf("%s: ok=%v", c.name, got)
		}
	}
}

// A symbol is put into the ticker URL as is: anything but a plain market
// name is refused before any request or record.
func TestPlaceOrderRefusesMalformedSymbol(t *testing.T) {
	h := pinTestHandler()
	h.marketExists = func(context.Context, config.ExchangeProvider, string) error {
		t.Fatal("malformed symbol reached the exchange")
		return nil
	}
	h.SetTradedSymbolRecorder(func(context.Context, string, string) error {
		t.Fatal("malformed symbol recorded")
		return nil
	})
	rec := httptest.NewRecorder()
	h.PlaceOrder(rec, httptest.NewRequest(http.MethodPost, "/api/trade/order", strings.NewReader(`{"symbol":"BTCTHB&x=1","side":"BUY","quantity":1,"price":100}`)))
	if rec.Code != http.StatusBadRequest {
		t.Fatalf("got %d %s", rec.Code, rec.Body)
	}
}

// An order sized by the balance of another account or exchange is not sent.
func TestPlaceOrderKeepsToTheAccountOfTheBalance(t *testing.T) {
	h := pinTestHandler()
	now := accountName(h.manager.GetCurrentProvider(), h.manager)
	for account, sent := range map[string]bool{now: true, "": true, "bitkub:ab12cd": false, now + "x": false} {
		recorded := false
		h.SetTradedSymbolRecorder(func(context.Context, string, string) error { recorded = true; return nil })
		rec := httptest.NewRecorder()
		h.PlaceOrder(rec, httptest.NewRequest(http.MethodPost, "/api/trade/order", strings.NewReader(`{"symbol":"BTCUSDT","side":"SELL","quantity":1,"price":100,"account":"`+account+`"}`)))
		if recorded != sent || !sent && rec.Code != http.StatusConflict {
			t.Errorf("%q: got on=%v code=%d, want on=%v", account, recorded, rec.Code, sent)
		}
	}
}

// With keys of their own for the strategy bots, an order sized by the main
// account's balance is refused, and the other way round.
func TestStrategyOrdersGoToTheirOwnAccount(t *testing.T) {
	h := pinTestHandler()
	main := accountName(config.ExchangeBinanceTH, h.manager)
	if _, err := h.manager.ConfigureStrategyAccount(context.Background(), "binance_th", "strategy-key", "dummy", false); err != nil {
		t.Fatal(err)
	}
	account, own, err := h.manager.StrategyAccount(context.Background(), config.ExchangeBinanceTH)
	if err != nil || !own {
		t.Fatalf("own=%v err=%v", own, err)
	}
	h.SetTradedSymbolRecorder(func(context.Context, string, string) error { return errors.New("stop here") })
	for name, wantRecord := range map[string]bool{main: false, accountName(config.ExchangeBinanceTH, account): true} {
		rec := httptest.NewRecorder()
		h.PlaceOrder(rec, httptest.NewRequest(http.MethodPost, "/api/trade/order", strings.NewReader(`{"symbol":"BTCTHB","side":"SELL","quantity":1,"price":100,"account":"`+name+`"}`)))
		if got := strings.Contains(errorOf(t, rec), "not recorded"); got != wantRecord || rec.Code != http.StatusConflict {
			t.Errorf("%q: %d %s", name, rec.Code, rec.Body)
		}
	}
}

func TestOrdersOfBothAccountsAreListedOnce(t *testing.T) {
	all, other, err := mergeOrders([]exchange.Order{{OrderID: 1}, {OrderID: 2}}, []exchange.Order{{OrderID: 2}, {OrderID: 3}})
	if err != nil || len(all) != 3 || len(other) != 1 || other[0] != 3 {
		t.Fatalf("got %v %v %v", all, other, err)
	}
	if _, _, err := mergeOrders([]exchange.Order{}, "?"); err == nil {
		t.Fatal("a list that cannot be read must not pass as empty")
	}
}

func TestExchangeKeysAreSavedForTheNamedBots(t *testing.T) {
	m := pinTestHandler().manager
	h := NewExchangeHandler(m)
	save := func(method, body string) int {
		rec := httptest.NewRecorder()
		req := httptest.NewRequest(method, "/api/exchange/configure", strings.NewReader(body))
		if method == http.MethodDelete {
			h.DeleteExchange(rec, req)
		} else {
			h.ConfigureExchange(rec, req)
		}
		return rec.Code
	}
	if code := save(http.MethodPost, `{"provider":"binance_th","api_key":"strategy-key","api_secret":"dummy","account":"strategy"}`); code != http.StatusOK {
		t.Fatalf("got %d", code)
	}
	if m.HasKeys(config.ExchangeBinanceTH) {
		t.Fatal("the strategy bots' keys became the main ones")
	}
	if code := save(http.MethodPost, `{"provider":"binance_th","api_key":"some-key","api_secret":"dummy","account":"typo"}`); code != http.StatusBadRequest || m.HasKeys(config.ExchangeBinanceTH) {
		t.Fatalf("unknown account: got %d", code)
	}
	if code := save(http.MethodDelete, `{"provider":"binance_th","account":"strategy"}`); code != http.StatusOK {
		t.Fatalf("got %d", code)
	}
	if _, own, _ := m.StrategyAccount(context.Background(), config.ExchangeBinanceTH); own {
		t.Fatal("deleted keys are still used")
	}
}
