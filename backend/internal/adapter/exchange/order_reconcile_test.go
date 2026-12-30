package exchange

import (
	"context"
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"trading-bot-system/backend/internal/config"
)

// All tests use local httptest servers with dummy keys; nothing reaches a
// real exchange.

func newTestTHAdapter(t *testing.T, h http.HandlerFunc) *BinanceTHAdapter {
	t.Helper()
	srv := httptest.NewServer(h)
	t.Cleanup(srv.Close)
	a := NewBinanceTHAdapter("test-key", "test-secret")
	a.baseURL = srv.URL
	a.httpClient = &http.Client{Timeout: 200 * time.Millisecond}
	return a
}

func TestTHPlaceOrderSendsClientOrderID(t *testing.T) {
	var got string
	a := newTestTHAdapter(t, func(w http.ResponseWriter, r *http.Request) {
		got = r.URL.Query().Get("newClientOrderId")
		w.Write([]byte(`{"symbol":"BTCTHB","orderId":7,"clientOrderId":"grid-abc-1","status":"FILLED","executedQty":"0.5"}`))
	})
	o, err := a.PlaceOrderWithClientID(context.Background(), "BTCTHB", "BUY", "LIMIT", 0.5, 100, "GTC", "grid-abc-1")
	if err != nil {
		t.Fatal(err)
	}
	if got != "grid-abc-1" {
		t.Fatalf("newClientOrderId = %q", got)
	}
	if r := reportFromOrder(o); r.Status != "FILLED" || r.ExecutedQty != 0.5 || r.ClientOrderID != "grid-abc-1" {
		t.Fatalf("report = %+v", r)
	}
}

func TestTHPlaceOrderClassifiesOutcomes(t *testing.T) {
	cases := []struct {
		name    string
		handler http.HandlerFunc
		unknown bool
	}{
		{"timeout", func(w http.ResponseWriter, r *http.Request) { time.Sleep(500 * time.Millisecond) }, true},
		{"5xx", func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(http.StatusServiceUnavailable) }, true},
		{"unparsable 200", func(w http.ResponseWriter, r *http.Request) { w.Write([]byte(`{not json`)) }, true},
		{"4xx reject", func(w http.ResponseWriter, r *http.Request) {
			w.WriteHeader(http.StatusBadRequest)
			w.Write([]byte(`{"code":-2010,"msg":"insufficient balance"}`))
		}, false},
		{"api error in 200", func(w http.ResponseWriter, r *http.Request) {
			w.Write([]byte(`{"code":-1013,"msg":"filter failure"}`))
		}, false},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			a := newTestTHAdapter(t, tc.handler)
			_, err := a.PlaceOrderWithClientID(context.Background(), "BTCTHB", "BUY", "MARKET", 1, 0, "", "grid-x-1")
			if err == nil {
				t.Fatal("expected an error")
			}
			if IsOrderStateUnknown(err) != tc.unknown {
				t.Fatalf("IsOrderStateUnknown = %v, want %v (err: %v)", !tc.unknown, tc.unknown, err)
			}
		})
	}
}

func TestTHGetOrderByClientID(t *testing.T) {
	a := newTestTHAdapter(t, func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodGet || r.URL.Query().Get("signature") == "" {
			t.Errorf("lookup must be a signed GET, got %s %s", r.Method, r.URL)
		}
		switch r.URL.Query().Get("origClientOrderId") {
		case "grid-known-1":
			w.Write([]byte(`{"clientOrderId":"grid-known-1","status":"PARTIALLY_FILLED","executedQty":"0.25"}`))
		case "grid-missing-1":
			w.WriteHeader(http.StatusBadRequest)
			w.Write([]byte(`{"code":-2013,"msg":"Order does not exist."}`))
		default:
			w.WriteHeader(http.StatusInternalServerError)
		}
	})
	ctx := context.Background()

	o, err := a.GetOrderByClientID(ctx, "BTCTHB", "grid-known-1")
	if err != nil {
		t.Fatal(err)
	}
	if r := reportFromOrder(o); r.Status != "PARTIALLY_FILLED" || r.ExecutedQty != 0.25 {
		t.Fatalf("report = %+v", r)
	}

	if _, err := a.GetOrderByClientID(ctx, "BTCTHB", "grid-missing-1"); !errors.Is(err, ErrOrderNotFound) {
		t.Fatalf("missing order: err = %v, want ErrOrderNotFound", err)
	}
	if _, err := a.GetOrderByClientID(ctx, "BTCTHB", "grid-broken-1"); err == nil || errors.Is(err, ErrOrderNotFound) {
		t.Fatalf("a server error must not look like not-found: %v", err)
	}
	if _, err := a.GetOrderByClientID(ctx, "BTCTHB", "bad id&x=1"); err == nil {
		t.Fatal("an invalid client order ID must be refused before any request")
	}
}

func TestExecutorTagsOrdersAndLooksThemUp(t *testing.T) {
	var placedID string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		q := r.URL.Query()
		switch r.Method {
		case http.MethodPost:
			placedID = q.Get("newClientOrderId")
			w.WriteHeader(http.StatusBadGateway)
		case http.MethodGet:
			if q.Get("origClientOrderId") != placedID {
				w.WriteHeader(http.StatusBadRequest)
				w.Write([]byte(`{"code":-2013,"msg":"Order does not exist."}`))
				return
			}
			w.Write([]byte(`{"clientOrderId":"` + placedID + `","status":"FILLED","executedQty":"1"}`))
		}
	}))
	defer srv.Close()

	m := &ExchangeManager{currentProvider: config.ExchangeBinance, binanceExecutor: NewBinanceOrderExecutorWithBaseURL("k", "s", srv.URL)}
	ctx := context.Background()
	_, err := m.PlaceOrderWithClientID(ctx, "BTCUSDT", "BUY", 1, 0, "grid-run-1")
	if !IsOrderStateUnknown(err) {
		t.Fatalf("502 must be an unknown outcome, got %v", err)
	}
	if placedID != "grid-run-1" {
		t.Fatalf("newClientOrderId = %q", placedID)
	}
	r, err := m.LookupOrderByClientID(ctx, "BTCUSDT", "grid-run-1")
	if err != nil || r.Status != "FILLED" || r.ExecutedQty != 1 {
		t.Fatalf("lookup = %+v, %v", r, err)
	}
	if _, err := m.LookupOrderByClientID(ctx, "BTCUSDT", "grid-run-2"); !errors.Is(err, ErrOrderNotFound) {
		t.Fatalf("err = %v, want ErrOrderNotFound", err)
	}
}

func TestUnsupportedExchangeCannotReconcile(t *testing.T) {
	m := &ExchangeManager{currentProvider: config.ExchangeProvider("unknown")}
	if _, err := m.LookupOrderByClientID(context.Background(), "THB_BTC", "grid-a-1"); !errors.Is(err, ErrReconcileUnsupported) {
		t.Fatalf("err = %v, want ErrReconcileUnsupported", err)
	}
	if _, err := m.PlaceOrderWithClientID(context.Background(), "THB_BTC", "BUY", 1, 1, "grid-a-1"); !errors.Is(err, ErrReconcileUnsupported) {
		t.Fatalf("err = %v, want ErrReconcileUnsupported", err)
	}
}

func TestIsOrderStateUnknownPlainErrors(t *testing.T) {
	if IsOrderStateUnknown(nil) || IsOrderStateUnknown(errors.New("rejected")) {
		t.Fatal("nil and plain errors are definitive")
	}
	if !strings.Contains(ErrOrderStateUnknown.Error(), "unknown") {
		t.Fatal("sentinel text changed")
	}
}

func TestCancelOrderByClientID(t *testing.T) {
	var gotMethod, gotID string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		gotMethod, gotID = r.Method, r.URL.Query().Get("origClientOrderId")
		switch gotID {
		case "grid-open-1":
			w.Write([]byte(`{"clientOrderId":"grid-open-1","status":"CANCELED"}`))
		case "grid-done-1":
			w.WriteHeader(http.StatusBadRequest)
			w.Write([]byte(`{"code":-2011,"msg":"Unknown order sent."}`))
		default:
			w.WriteHeader(http.StatusBadRequest)
			w.Write([]byte(`{"code":-1100,"msg":"bad param"}`))
		}
	}))
	defer srv.Close()

	m := &ExchangeManager{currentProvider: config.ExchangeBinance, binanceExecutor: NewBinanceOrderExecutorWithBaseURL("k", "s", srv.URL)}
	ctx := context.Background()
	if err := m.CancelOrderByClientID(ctx, "BTCUSDT", "grid-open-1", time.Now()); err != nil || gotMethod != http.MethodDelete {
		t.Fatalf("cancel = %v via %s", err, gotMethod)
	}
	if err := m.CancelOrderByClientID(ctx, "BTCUSDT", "grid-done-1", time.Now()); !errors.Is(err, ErrOrderNotFound) {
		t.Fatalf("err = %v, want ErrOrderNotFound", err)
	}
	if err := m.CancelOrderByClientID(ctx, "BTCUSDT", "grid-bad-1", time.Now()); err == nil || errors.Is(err, ErrOrderNotFound) {
		t.Fatalf("err = %v, want a plain error", err)
	}
	if err := (&ExchangeManager{currentProvider: "unknown"}).CancelOrderByClientID(ctx, "X", "grid-a-1", time.Now()); !errors.Is(err, ErrReconcileUnsupported) {
		t.Fatalf("err = %v, want ErrReconcileUnsupported", err)
	}
}

// A cancel can replace the client order ID (Binance invents one when none is
// sent). The partial fill must still be found afterwards, on both exchanges.
func TestPartialFillIsFoundAfterACancel(t *testing.T) {
	for _, tc := range []struct {
		provider config.ExchangeProvider
		quote    string
		keepsID  bool
	}{
		{config.ExchangeBinance, "cummulativeQuoteQty", true},
		{config.ExchangeBinanceTH, "cumulativeQuoteQty", false},
	} {
		t.Run(string(tc.provider), func(t *testing.T) {
			cancelled := false
			var newID string
			h := func(w http.ResponseWriter, r *http.Request) {
				q := r.URL.Query()
				status := "PARTIALLY_FILLED"
				switch {
				case q.Get("orderId") != "" && q.Get("orderId") != "77",
					q.Get("orderId") == "" && cancelled:
					w.WriteHeader(http.StatusBadRequest)
					w.Write([]byte(`{"code":-2013,"msg":"Order does not exist."}`))
					return
				case r.Method == http.MethodDelete:
					cancelled, newID = true, q.Get("newClientOrderId")
				}
				if cancelled {
					status = "CANCELED"
				}
				w.Write([]byte(`{"orderId":77,"clientOrderId":"x","status":"` + status + `","side":"SELL","executedQty":"0.4","` + tc.quote + `":"36"}`))
			}
			srv := httptest.NewServer(http.HandlerFunc(h))
			defer srv.Close()
			m := &ExchangeManager{
				currentProvider:  tc.provider,
				binanceExecutor:  NewBinanceOrderExecutorWithBaseURL("k", "s", srv.URL),
				binanceTHAdapter: newTestTHAdapter(t, h),
			}
			ctx := context.Background()
			if _, err := m.LookupOrderByClientID(ctx, "BTCUSDT", "grid-part-1"); err != nil {
				t.Fatal(err)
			}
			if err := m.CancelOrderByClientID(ctx, "BTCUSDT", "grid-part-1", time.Now()); err != nil {
				t.Fatal(err)
			}
			if (newID == "grid-part-1") != tc.keepsID {
				t.Fatalf("newClientOrderId = %q", newID)
			}
			r, err := m.LookupOrderByClientID(ctx, "BTCUSDT", "grid-part-1")
			if err != nil || r.Status != "CANCELED" || r.ExecutedQty != 0.4 || r.AvgPrice != 90 {
				t.Fatalf("report = %+v, %v", r, err)
			}
		})
	}
}

// New keys, for live instead of testnet or for another account, must not carry
// a position along: no order, lookup, cancel or price until a restart.
func TestBotStaysOnTheKeysItStartedWith(t *testing.T) {
	calls := 0
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls++
		w.Write([]byte(`{"orderId":5,"status":"FILLED","executedQty":"1"}`))
	}))
	defer srv.Close()
	m := &ExchangeManager{
		currentProvider: config.ExchangeBinance,
		apiKeys:         map[string]*config.ExchangeAPIKey{"binance": {APIKey: "k", UseTestnet: true}},
		binanceExecutor: NewBinanceOrderExecutorWithBaseURL("k", "s", srv.URL),
	}
	ctx := context.Background()
	keys := func() error { _, err := m.botKeyState(config.ExchangeBinance); return err }
	place := func(id string) error {
		_, err := m.PlaceOrderWithClientIDOn(ctx, config.ExchangeBinance, "BTCUSDT", "SELL", 1, 0, id)
		return err
	}
	if err := place("grid-net-1"); err != nil {
		t.Fatal(err)
	}
	m.apiKeys["binance"] = &config.ExchangeAPIKey{APIKey: "live", UseTestnet: false}
	before := calls
	if err := place("grid-net-2"); !errors.Is(err, errBotKeysChanged) || IsOrderStateUnknown(err) {
		t.Fatalf("place = %v", err)
	}
	if _, err := m.LookupOrderByClientID(ctx, "BTCUSDT", "grid-net-1"); err == nil || errors.Is(err, ErrOrderNotFound) {
		t.Fatalf("lookup = %v", err)
	}
	if err := m.CancelOrderByClientID(ctx, "BTCUSDT", "grid-net-1", time.Now()); err == nil || errors.Is(err, ErrOrderNotFound) {
		t.Fatalf("cancel = %v", err)
	}
	if calls != before {
		t.Fatal("the live account was contacted")
	}
	if keys() == nil {
		t.Fatal("a price of other keys must not be used")
	}
	m.apiKeys["binance"] = &config.ExchangeAPIKey{APIKey: "k2", UseTestnet: true}
	if err := place("grid-net-4"); !errors.Is(err, errBotKeysChanged) {
		t.Fatalf("another account of the same network: %v", err)
	}
	m.apiKeys["binance"] = &config.ExchangeAPIKey{APIKey: "k", UseTestnet: false}
	if keys() == nil {
		t.Fatal("the same key on the other network must be refused")
	}
	m.apiKeys["binance"] = &config.ExchangeAPIKey{APIKey: "k", UseTestnet: true}
	if err := place("grid-net-3"); err != nil {
		t.Fatalf("the first keys must work: %v", err)
	}
	save := func(testnet bool) {
		t.Helper()
		if err := m.ConfigureExchange("binance", "k", "s", testnet); err != nil {
			t.Fatal(err)
		}
	}
	save(false)
	if keys() == nil {
		t.Fatal("the other network must be refused")
	}
	save(true) // back to the first keys: the bot can look after its position again
	if err := keys(); err != nil {
		t.Fatal(err)
	}

	// A price read across a change, even there and back, does not count.
	m.binanceAdapter = NewBinanceAdapter("k", "s", true)
	flip := true
	ticker := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if flip {
			save(false)
			save(true)
		}
		w.Write([]byte(`{"symbol":"BTCUSDT","lastPrice":"50","price":"50"}`))
	}))
	defer ticker.Close()
	old := http.DefaultTransport
	http.DefaultTransport = redirectTo(ticker.URL)
	defer func() { http.DefaultTransport = old }()
	if p, err := m.GetBotTicker(ctx, config.ExchangeBinance, "BTCUSDT"); err == nil {
		t.Fatalf("price of a changed account used: %+v", p)
	}
	flip = false
	if p, err := m.GetBotTicker(ctx, config.ExchangeBinance, "BTCUSDT"); err != nil || p.LastPrice != 50 {
		t.Fatalf("ticker = %+v, %v", p, err)
	}
}

// redirectTo sends every request to a local test server.
type redirectTo string

func (to redirectTo) RoundTrip(r *http.Request) (*http.Response, error) {
	r = r.Clone(r.Context())
	r.URL.Scheme, r.URL.Host = "http", strings.TrimPrefix(string(to), "http://")
	return (&http.Transport{DisableKeepAlives: true}).RoundTrip(r)
}

func TestARefusedFirstOrderDoesNotTieTheBotToItsKeys(t *testing.T) {
	status := http.StatusBadRequest
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(status)
		w.Write([]byte(`{"code":-2015,"msg":"Invalid API-key, IP, or permissions for action."}`))
	}))
	defer srv.Close()
	m := &ExchangeManager{
		apiKeys:         map[string]*config.ExchangeAPIKey{"binance": {APIKey: "read-only"}},
		binanceExecutor: NewBinanceOrderExecutorWithBaseURL("k", "s", srv.URL),
	}
	place := func(id string) {
		if _, err := m.PlaceOrderWithClientIDOn(context.Background(), config.ExchangeBinance, "BTCUSDT", "BUY", 1, 0, id); err == nil {
			t.Fatal("expected an error")
		}
	}
	place("grid-ref-1")
	if len(m.botKeys) != 0 {
		t.Fatal("a refused first order must not pin the keys")
	}
	status = http.StatusBadGateway // may have gone through
	place("grid-ref-2")
	status = http.StatusBadRequest
	place("grid-ref-3")
	if len(m.botKeys) != 1 {
		t.Fatal("an order that may exist must pin the keys")
	}
}

func TestSizingAnExitNeedsTheKeysOfTheBot(t *testing.T) {
	m := &ExchangeManager{
		apiKeys: map[string]*config.ExchangeAPIKey{"bitkub": {APIKey: "new"}},
		botKeys: map[config.ExchangeProvider]botKey{config.ExchangeBitkub: {apiKey: "old"}},
	}
	if _, _, err := m.SellableQuantity(context.Background(), config.ExchangeBitkub, "THB_BTC", 1, true); !errors.Is(err, errBotKeysChanged) {
		t.Fatalf("err = %v", err)
	}
	m.ForgetBotKeys(map[string]bool{"bitkub": true}) // an order of the last run is still out there
	if _, err := m.botKeyState(config.ExchangeBitkub); err == nil {
		t.Fatal("the keys of an open order must stay")
	}
	m.ForgetBotKeys(map[string]bool{"binance": true}) // a new run
	if _, err := m.botKeyState(config.ExchangeBitkub); err != nil {
		t.Fatal(err)
	}
}

func TestKeysAreNotReplacedUnderARunningBot(t *testing.T) {
	running := true
	m := &ExchangeManager{
		apiKeys: map[string]*config.ExchangeAPIKey{"bitkub": {APIKey: "old"}},
		botKeys: map[config.ExchangeProvider]botKey{config.ExchangeBitkub: {apiKey: "old"}},
	}
	m.SetBotRunning(func() bool { return running })
	if err := m.ConfigureExchange("bitkub", "new", "s", false); err == nil || m.apiKeys["bitkub"].APIKey != "old" {
		t.Fatalf("keys replaced while the bot holds a position: %v", err)
	}
	if err := m.ConfigureExchange("bitkub", "old", "s2", false); err != nil {
		t.Fatal(err) // the same key with a corrected secret
	}
	running = false
	if err := m.ConfigureExchange("bitkub", "new", "s", false); err != nil {
		t.Fatal(err)
	}
}
