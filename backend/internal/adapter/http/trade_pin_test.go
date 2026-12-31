package http

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"slices"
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

// ownAccountHandler has main and strategy keys, made up; no request may leave the test.
func ownAccountHandler(t *testing.T) *TradeHandler {
	t.Helper()
	h := pinTestHandler()
	if err := h.manager.ConfigureExchange("binance_th", "main-key", "dummy", false); err != nil {
		t.Fatal(err)
	}
	h.manager.UseStrategyKeysForTest("binance_th", "strategy-key")
	return h
}

// With keys of their own for the strategy bots, an order sized by the main
// account's balance is refused.
func TestStrategyOrdersGoToTheirOwnAccount(t *testing.T) {
	h := ownAccountHandler(t)
	account, own, err := h.manager.StrategyAccount(context.Background(), config.ExchangeBinanceTH)
	if err != nil || !own {
		t.Fatalf("own=%v err=%v", own, err)
	}
	h.SetTradedSymbolRecorder(func(context.Context, string, string) error { return errors.New("stop here") })
	for name, wantRecord := range map[string]bool{
		accountName(config.ExchangeBinanceTH, h.manager): false,
		accountName(config.ExchangeBinanceTH, account):   true,
	} {
		rec := httptest.NewRecorder()
		h.PlaceOrder(rec, httptest.NewRequest(http.MethodPost, "/api/trade/order", strings.NewReader(`{"symbol":"BTCTHB","side":"SELL","quantity":1,"price":100,"account":"`+name+`"}`)))
		if got := strings.Contains(errorOf(t, rec), "not recorded"); got != wantRecord || rec.Code != http.StatusConflict {
			t.Errorf("%q: %d %s", name, rec.Code, rec.Body)
		}
	}
}

func TestAnOrderIsLookedUpOnTheNamedAccount(t *testing.T) {
	h := ownAccountHandler(t)
	main := h.manager.AccountTag("binance_th")
	for name, want := range map[string][]bool{"main": {true}, "": {false, true}} {
		var tried []bool
		err := h.byOrderID(context.Background(), config.ExchangeBinanceTH, name, func(a *exchange.ExchangeManager) error {
			tried = append(tried, a.AccountTag("binance_th") == main)
			return errors.New("no such order")
		})
		if err == nil || !slices.Equal(tried, want) {
			t.Errorf("%q: tried main %v, err %v", name, tried, err)
		}
	}
}

// With one account the main list is empty, so nothing is cancelled twice.
func TestTheMainAccountIsListedApartOnlyWhenThereAreTwo(t *testing.T) {
	rec := httptest.NewRecorder()
	pinTestHandler().GetOpenOrders(rec, httptest.NewRequest(http.MethodGet, "/api/trade/open-orders?symbol=BTCTHB&account=main", nil))
	if rec.Code != http.StatusOK || !strings.Contains(rec.Body.String(), `"own_account":false`) {
		t.Fatalf("got %d %s", rec.Code, rec.Body)
	}
	h := ownAccountHandler(t)
	if err := h.manager.DeleteExchange("binance_th"); err != nil {
		t.Fatal(err)
	}
	rec = httptest.NewRecorder()
	h.GetOpenOrders(rec, httptest.NewRequest(http.MethodGet, "/api/trade/open-orders?symbol=BTCTHB&account=main", nil))
	if rec.Code != http.StatusBadGateway {
		t.Fatalf("main keys removed: its orders cannot be read, got %d %s", rec.Code, rec.Body)
	}
}

// The owner's word about one exchange must not reach bots that trade on another.
func TestStrategyKeysOfAnExchangeNotInUseStay(t *testing.T) {
	m := ownAccountHandler(t).manager
	if err := m.ConfigureExchange("bitkub", "main-key", "dummy", false); err != nil {
		t.Fatal(err)
	}
	if err := m.SetCurrentProvider(config.ExchangeBitkub); err != nil {
		t.Fatal(err)
	}
	h := NewExchangeHandler(m)
	asked := false
	h.SetStrategyUse(func(context.Context, OwnerChecked) (StrategyUse, error) { asked = true; return StrategyUse{}, nil })
	rec := httptest.NewRecorder()
	h.StrategyAccount(rec, httptest.NewRequest(http.MethodDelete, "/api/exchange/strategy-account", strings.NewReader(`{"provider":"binance_th","orders_closed":true,"coins_sold":true}`)))
	if _, own, _ := m.StrategyAccount(context.Background(), config.ExchangeBinanceTH); rec.Code != http.StatusBadRequest || asked || !own {
		t.Fatalf("got %d, bots told: %v, own keys kept: %v", rec.Code, asked, own)
	}
}

func TestStrategyKeysChangeOnlyWhileTheBotsStandStill(t *testing.T) {
	m := ownAccountHandler(t).manager
	if err := m.SetCurrentProvider(config.ExchangeBinanceTH); err != nil {
		t.Fatal(err)
	}
	h := NewExchangeHandler(m)
	del := func(body string) (int, string) {
		rec := httptest.NewRecorder()
		h.StrategyAccount(rec, httptest.NewRequest(http.MethodDelete, "/api/exchange/strategy-account", strings.NewReader(body)))
		return rec.Code, rec.Body.String()
	}
	const plain, moved = `{"provider":"binance_th","orders_closed":true}`, `{"provider":"binance_th","orders_closed":true,"coins_moved":true}`
	own := func() bool {
		_, own, _ := m.StrategyAccount(context.Background(), config.ExchangeBinanceTH)
		return own
	}
	refused := func(name, body string, use StrategyUse, err error) {
		t.Helper()
		h.SetStrategyUse(func(context.Context, OwnerChecked) (StrategyUse, error) { return use, err })
		if code, answer := del(body); code != http.StatusBadRequest || !own() {
			t.Errorf("%s: %d %s, own=%v", name, code, answer, own())
		}
	}
	if code, _ := del(moved); code != http.StatusBadRequest || !own() {
		t.Error("changed without asking the strategy service")
	}
	refused("moved and sold", `{"provider":"binance_th","orders_closed":true,"coins_moved":true,"coins_sold":true}`, StrategyUse{}, nil)
	refused("orders not looked at", `{"provider":"binance_th","coins_moved":true}`, StrategyUse{}, nil)
	refused("no answer", moved, StrategyUse{}, errors.New("down"))
	refused("running", moved, StrategyUse{Busy: []string{"grid is on"}}, nil)
	refused("open orders", moved, StrategyUse{Orders: []string{"grid BTCTHB: open orders"}}, nil)
	refused("holding coins", plain, StrategyUse{Holding: []string{"grid BTCTHB"}}, nil)
	told := false
	h.SetStrategyUse(func(context.Context, OwnerChecked) (StrategyUse, error) { told = true; return StrategyUse{}, nil })
	if code := func() int {
		rec := httptest.NewRecorder()
		h.StrategyAccount(rec, httptest.NewRequest(http.MethodPost, "/api/exchange/strategy-account", strings.NewReader(`{"provider":"binance_th","api_key":"new-key","api_secret":"dummy","orders_closed":true}`)))
		return rec.Code
	}(); code != http.StatusBadRequest {
		t.Errorf("keys that cannot be checked were saved: %d", code)
	}
	if told {
		t.Error("the bots were told to forget before the keys were found good")
	}
	asked := false
	h.SetStrategyUse(func(context.Context, OwnerChecked) (StrategyUse, error) { asked = true; return StrategyUse{}, nil })
	if code, _ := del(strings.Replace(moved, "binance_th", "bitkub", 1)); code != http.StatusBadRequest || asked {
		t.Errorf("another exchange: %d, bots told to forget: %v", code, asked)
	}
	rec := httptest.NewRecorder()
	h.DeleteExchange(rec, httptest.NewRequest(http.MethodDelete, "/api/exchange/configure", strings.NewReader(plain)))
	if rec.Code != http.StatusBadRequest || !m.HasKeys(config.ExchangeBinanceTH) {
		t.Errorf("main keys deleted under a separate strategy account: %d", rec.Code)
	}
	h.SetStrategyUse(func(context.Context, OwnerChecked) (StrategyUse, error) {
		return StrategyUse{Holding: []string{"grid BTCTHB"}}, nil
	})
	if code, answer := del(moved); code != http.StatusOK || own() {
		t.Errorf("coins moved: %d %s", code, answer)
	}
	if !m.HasKeys(config.ExchangeBinanceTH) {
		t.Error("the main keys went too")
	}
}

func TestTheStrategyServiceMustAnswerInFull(t *testing.T) {
	for body, ok := range map[string]bool{`{"busy":[],"orders":[],"holding":["grid BTCTHB"]}`: true, `{}`: false, `{"busy":[],"holding":[]}`: false, `nope`: false} {
		srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if r.Method != http.MethodPost || r.URL.Path != "/api/real-grid/account-change" {
				w.WriteHeader(http.StatusNotFound)
			}
			_, _ = w.Write([]byte(body))
		}))
		if _, err := AskStrategyUse(srv.URL, "")(context.Background(), OwnerChecked{}); (err == nil) != ok {
			t.Errorf("%s: %v", body, err)
		}
		srv.Close()
	}
}

func TestTheExchangeStaysWhileStrategyBotsHaveTheirOwnAccountInUse(t *testing.T) {
	m := ownAccountHandler(t).manager
	h := NewExchangeHandler(m)
	use := StrategyUse{Holding: []string{"grid BTCTHB"}}
	h.SetStrategyUse(func(context.Context, OwnerChecked) (StrategyUse, error) { return use, nil })
	if err := m.SetCurrentProvider(config.ExchangeBinanceTH); err != nil {
		t.Fatal(err)
	}
	set := func() config.ExchangeProvider {
		h.SetExchange(httptest.NewRecorder(), httptest.NewRequest(http.MethodPost, "/api/exchange/set", strings.NewReader(`{"provider":"bitkub"}`)))
		return m.GetCurrentProvider()
	}
	if err := m.ConfigureExchange("bitkub", "main-key", "dummy", false); err != nil {
		t.Fatal(err)
	}
	if got := set(); got != config.ExchangeBinanceTH {
		t.Fatalf("left with coins there: %s", got)
	}
	use = StrategyUse{}
	if got := set(); got != config.ExchangeBitkub {
		t.Fatalf("nothing in the way, still %s", got)
	}
	// Nor back to it with coins of the exchange used meanwhile.
	use = StrategyUse{Holding: []string{"grid BTCTHB"}}
	h.SetExchange(httptest.NewRecorder(), httptest.NewRequest(http.MethodPost, "/api/exchange/set", strings.NewReader(`{"provider":"binance_th"}`)))
	if got := m.GetCurrentProvider(); got != config.ExchangeBitkub {
		t.Fatalf("went to their own account with other coins: %s", got)
	}
}

// The kill switch cannot cancel with new keys what the old ones left open.
func TestMainKeysStayWhileOrdersMayBeOpen(t *testing.T) {
	save := `{"provider":"bitkub","api_key":"next-one","api_secret":"dummy"}`
	closed := strings.Replace(save, "}", `,"orders_closed":true}`, 1)
	for name, c := range map[string]struct {
		symbols []string
		err     error
		body    string
		want    bool
	}{
		"none on record":       {nil, nil, save, false},
		"none, owner looked":   {nil, nil, closed, true},
		"orders not readable":  {[]string{"BTCTHB"}, nil, save, false}, // Bitkub lists none
		"symbols not readable": {nil, errors.New("down"), save, false},
		"the owner looked":     {[]string{"BTCTHB"}, nil, closed, true},
		"another secret":       {[]string{"BTCTHB"}, nil, strings.Replace(strings.Replace(save, "next-one", "main-one", 1), "dummy", "typo", 1), false},
		"the same key again":   {[]string{"BTCTHB"}, nil, strings.Replace(save, "next-one", "main-one", 1), true},
	} {
		m := pinTestHandler().manager
		if err := m.ConfigureExchange("bitkub", "main-one", "dummy", false); err != nil {
			t.Fatal(err)
		}
		before := m.AccountTag("bitkub")
		h := NewExchangeHandler(m)
		h.SetTradedSymbols(func(context.Context, string) ([]string, error) { return c.symbols, c.err })
		rec := httptest.NewRecorder()
		h.ConfigureExchange(rec, httptest.NewRequest(http.MethodPost, "/api/exchange/configure", strings.NewReader(c.body)))
		if got := rec.Code == http.StatusOK; got != c.want || !c.want && m.AccountTag("bitkub") != before {
			t.Errorf("%s: save: %d %s", name, rec.Code, rec.Body)
		}
		if name == "the same key again" {
			continue
		}
		rec = httptest.NewRecorder()
		h.DeleteExchange(rec, httptest.NewRequest(http.MethodDelete, "/api/exchange/configure", strings.NewReader(c.body)))
		if got := !m.HasKeys(config.ExchangeBitkub); got != c.want {
			t.Errorf("%s: delete: %d %s", name, rec.Code, rec.Body)
		}
	}
}

// The owner's word does not cover an order a bot sent after they looked.
func TestTheOwnersWordIsNotForLaterOrders(t *testing.T) {
	m := pinTestHandler().manager
	if err := m.ConfigureExchange("bitkub", "main-one", "dummy", false); err != nil {
		t.Fatal(err)
	}
	h := NewExchangeHandler(m)
	h.SetTradedSymbols(func(context.Context, string) ([]string, error) { return []string{"BTCTHB"}, nil })
	m.NoteStart()
	rec := httptest.NewRecorder()
	h.ConfigureExchange(rec, httptest.NewRequest(http.MethodPost, "/api/exchange/configure", strings.NewReader(`{"provider":"bitkub","api_key":"next-one","api_secret":"dummy","orders_closed":true}`)))
	if rec.Code == http.StatusOK {
		t.Fatalf("changed: %s", rec.Body)
	}
}
