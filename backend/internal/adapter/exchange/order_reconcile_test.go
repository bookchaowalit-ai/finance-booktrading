package exchange

import (
	"context"
	"errors"
	"fmt"
	"net"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strconv"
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

// redirectTo sends every request to a local test server.
type redirectTo string

func (to redirectTo) RoundTrip(r *http.Request) (*http.Response, error) {
	r = r.Clone(r.Context())
	r.URL.Scheme, r.URL.Host = "http", strings.TrimPrefix(string(to), "http://")
	return (&http.Transport{DisableKeepAlives: true}).RoundTrip(r)
}

// An order goes out with, and is judged by, the keys its ID names.
func TestOrdersKeepToTheirKeys(t *testing.T) {
	posts, found, history := 0, false, "[]"
	a := newTestTHAdapter(t, func(w http.ResponseWriter, r *http.Request) {
		if r.Method == http.MethodPost {
			posts++
		}
		if found {
			w.Write([]byte(`{"orderId":5,"status":"FILLED","side":"SELL","executedQty":"1"}`))
			return
		}
		if strings.HasSuffix(r.URL.Path, "/allOrders") {
			w.Write([]byte(history))
			return
		}
		w.WriteHeader(http.StatusBadRequest)
		w.Write([]byte(`{"code":-2013,"msg":"Order does not exist."}`))
	})
	m := &ExchangeManager{binanceTHAdapter: a, apiKeys: map[string]*config.ExchangeAPIKey{"binance_th": {APIKey: "new"}}}
	ctx, own, other := context.Background(), "grid-r-1-"+accountTag("new", false), "grid-r-2-"+accountTag("old", false)
	if _, err := m.PlaceOrderWithClientIDOn(ctx, config.ExchangeBinanceTH, "BTCTHB", "SELL", 1, 0, other); err == nil || IsOrderStateUnknown(err) || posts != 0 {
		t.Fatalf("sent with other keys: err=%v posts=%d", err, posts)
	}
	if _, err := m.LookupOrderByClientIDOn(ctx, config.ExchangeBinanceTH, "BTCTHB", own, time.Now()); !errors.Is(err, ErrOrderNotFound) {
		t.Fatal(err)
	}
	if _, err := m.LookupOrderByClientIDOn(ctx, config.ExchangeBinanceTH, "BTCTHB", other, time.Now()); err == nil || errors.Is(err, ErrOrderNotFound) {
		t.Fatalf("a miss with other keys proves nothing: %v", err)
	}
	sent := time.Now()
	NoteSent("BTCTHB", other, "SELL", 1)
	history = `[{"orderId":8,"clientOrderId":"x","status":"CANCELED","side":"SELL","origQty":"1","executedQty":"0","time":` + strconv.FormatInt(sent.UnixMilli(), 10) + `}]`
	if _, err := m.LookupOrderByClientIDOn(ctx, config.ExchangeBinanceTH, "BTCTHB", other, sent); !errors.Is(err, ErrOtherKeys) || !errors.Is(err, ErrMayBeRenamed) {
		t.Fatalf("an order that looks like it is of another account: %v", err)
	}
	found = true
	if _, err := m.LookupOrderByClientIDOn(ctx, config.ExchangeBinanceTH, "BTCTHB", other, time.Now()); err != nil {
		t.Fatal(err)
	}
}

// A lookup that finds nothing is checked against the order history.
func TestAMissIsBelievedOnlyWhenTheHistoryAgrees(t *testing.T) {
	const id = "grid-h-1"
	other := `{"orderId":1,"clientOrderId":"x","status":"FILLED"}`
	full := "[" + strings.Repeat(other+",", historyPage-1) + other + "]"
	for name, tc := range map[string]struct {
		pages []string
		want  string // status, or the error
	}{
		"not there":      {[]string{"[" + other + "]"}, "not found"},
		"there":          {[]string{`[` + other + `,{"orderId":9,"clientOrderId":"` + id + `","status":"FILLED","executedQty":"1"}]`}, "FILLED"},
		"on the second":  {[]string{full, `[{"orderId":9,"clientOrderId":"` + id + `","status":"CANCELED"}]`}, "CANCELED"},
		"history down":   {[]string{""}, "unknown"},
		"no answer body": {[]string{"null"}, "unknown"},
	} {
		page := 0
		a := newTestTHAdapter(t, func(w http.ResponseWriter, r *http.Request) {
			if !strings.HasSuffix(r.URL.Path, "/allOrders") {
				w.WriteHeader(http.StatusBadRequest)
				w.Write([]byte(`{"code":-2013}`))
				return
			}
			if tc.pages[page] == "" {
				w.WriteHeader(http.StatusInternalServerError)
				return
			}
			w.Write([]byte(tc.pages[page]))
			page++
		})
		a.httpClient.Timeout = 5 * time.Second
		m := &ExchangeManager{binanceTHAdapter: a, apiKeys: map[string]*config.ExchangeAPIKey{}}
		report, err := m.LookupOrderByClientIDOn(context.Background(), config.ExchangeBinanceTH, "BTC"+strings.ReplaceAll(name, " ", ""), id, time.Now())
		got := "unknown"
		if err == nil {
			got = report.Status
		} else if errors.Is(err, ErrOrderNotFound) {
			got = "not found"
		}
		if got != tc.want {
			t.Errorf("%s: got %s (%v), want %s", name, got, err, tc.want)
		}
	}
}

// After a restart an order is still asked for by the exchange's own ID, but
// never on another exchange or network.
func TestAnOrderRefSurvivesARestart(t *testing.T) {
	rememberOrderID("https://a", "REF", "id-9", &Order{OrderID: 9})
	ref := OrderRef("REF", "id-9")
	exchangeOrderIDs.Delete(orderIDKey("REF", "id-9"))
	RestoreOrderRef("REF", "id-9", ref)
	if q := orderQuery("https://a", "REF", "id-9"); q != "symbol=REF&orderId=9" {
		t.Fatal(q)
	}
	if q := orderQuery("https://b", "REF", "id-9"); q != "symbol=REF&origClientOrderId=id-9" {
		t.Fatal(q)
	}
	RestoreOrderRef("REF", "id-10", "")
	if OrderRef("REF", "id-10") != "" {
		t.Fatal("an empty ref names an order")
	}
}

// Signal mode does not sell on the exchange that was selected before.
func TestSelectedOnlyHoldsForSells(t *testing.T) {
	m := &ExchangeManager{currentProvider: config.ExchangeBinance, apiKeys: map[string]*config.ExchangeAPIKey{}}
	if err := m.ConfigureExchange("binance", "one", "s", false); err != nil {
		t.Fatal(err)
	}
	snap := m.Snapshot()
	snap.SelectedOnly()
	if err := m.SetCurrentProvider(config.ExchangeBitkub); err != nil {
		t.Skip(err)
	}
	_, err := snap.PlaceOrderWithClientIDOn(context.Background(), config.ExchangeBinance, "BTCUSDT", "SELL", 1, 1, "sig-r-1-"+accountTag("one", false))
	if err == nil || !strings.Contains(err.Error(), "not the selected exchange") {
		t.Fatalf("err=%v", err)
	}
}

// Binance TH gave the cancelled order another ID before the bot saw its number.
func TestAnOrderThatMayBeRenamedIsNotGuessed(t *testing.T) {
	now := time.Now()
	entry := func(id int, side, qty, name string, at time.Time) string {
		return fmt.Sprintf(`{"orderId":%d,"clientOrderId":"%s","status":"CANCELED","side":"%s","origQty":"%s","executedQty":"0.4","time":%d}`, id, name, side, qty, at.UnixMilli())
	}
	mine := entry(5, "SELL", "1.00000000", "abc", now)
	for name, tc := range map[string]struct {
		list []string
		want string
	}{
		"mine":         {[]string{entry(1, "BUY", "1", "x", now), entry(2, "SELL", "2", "x", now), entry(3, "SELL", "1", "grid-other", now), entry(4, "SELL", "1", "x", now.Add(-4*time.Minute)), mine}, "may be"},
		"none":         {[]string{entry(2, "SELL", "2", "x", now)}, "not found"},
		"two could be": {[]string{mine, entry(6, "SELL", "1", "y", now)}, "may be"},
	} {
		a := newTestTHAdapter(t, func(w http.ResponseWriter, r *http.Request) {
			if !strings.HasSuffix(r.URL.Path, "/allOrders") {
				w.WriteHeader(http.StatusBadRequest)
				w.Write([]byte(`{"code":-2013}`))
				return
			}
			w.Write([]byte("[" + strings.Join(tc.list, ",") + "]"))
		})
		symbol := "REN" + strings.ReplaceAll(name, " ", "")
		NoteSent(symbol, "sig-n-1", "SELL", 1)
		order, err := a.FindOrder(context.Background(), symbol, "sig-n-1", now)
		got := "unknown"
		if err == nil {
			got = order.ExecutedQty
		} else if errors.Is(err, ErrOrderNotFound) {
			got = "not found"
		} else if errors.Is(err, ErrMayBeRenamed) {
			got = "may be"
		}
		if got != tc.want {
			t.Errorf("%s: got %s (%v), want %s", name, got, err, tc.want)
		}
	}
}

// A cancelled order keeps the ID the bot gave it, for the strategy to tell.
func TestARenamedOrderKeepsItsName(t *testing.T) {
	rememberOrderID("https://a", "NAME", "grid-n-1", &Order{OrderID: 77})
	order := &Order{OrderID: 77, ClientOrderID: "other"}
	if nameOrder("https://b", "NAME", order); order.ClientOrderID != "other" {
		t.Fatal("named after an order of another network")
	}
	if nameOrder("https://a", "NAME", order); order.ClientOrderID != "grid-n-1" {
		t.Fatal(order.ClientOrderID)
	}
}

func TestOldOrderIDsAreDropped(t *testing.T) {
	rememberOrderID("u", "OLD", "id-1", &Order{OrderID: 7})
	dropOldOrderIDs(time.Now().Add(time.Hour))
	if q := orderQuery("u", "OLD", "id-1"); q != "symbol=OLD&orderId=7" {
		t.Fatal(q)
	}
	dropOldOrderIDs(time.Now().Add(orderIDMaxAge + time.Hour))
	if q := orderQuery("u", "OLD", "id-1"); q != "symbol=OLD&origClientOrderId=id-1" {
		t.Fatal(q)
	}
}

func TestUnknownOutcomeCodesAreNotRejections(t *testing.T) {
	for code, unknown := range map[string]bool{"-1006": true, "-1007": true, "-2010": false} {
		resp := httptest.NewRecorder()
		resp.WriteHeader(http.StatusBadRequest)
		resp.WriteString(`{"code":` + code + `,"msg":"m"}`)
		if _, err := classifyOrderResponse(resp.Result(), nil); err == nil || IsOrderStateUnknown(err) != unknown {
			t.Fatalf("%s: %v", code, err)
		}
	}
}

func TestABadBalanceAnswerIsNotAnEmptyAccount(t *testing.T) {
	for status, body := range map[int]string{http.StatusServiceUnavailable: `{"message":"unavailable"}`, http.StatusOK: `{}`} {
		a := newTestTHAdapter(t, func(w http.ResponseWriter, r *http.Request) {
			w.WriteHeader(status)
			w.Write([]byte(body))
		})
		if _, err := a.GetBalances(context.Background()); err == nil {
			t.Errorf("HTTP %d %s read as an empty account", status, body)
		}
	}
}

func TestASnapshotKeepsItsKeys(t *testing.T) {
	m := &ExchangeManager{apiKeys: map[string]*config.ExchangeAPIKey{}}
	if err := m.ConfigureExchange("binance", "one", "s", false); err != nil {
		t.Fatal(err)
	}
	snap := m.Snapshot()
	if err := m.ConfigureExchange("binance", "two", "s", true); err != nil {
		t.Fatal(err)
	}
	if snap.AccountTag("binance") != accountTag("one", false) || snap.binanceExecutor == m.binanceExecutor {
		t.Fatal("the snapshot changed with the keys")
	}
	other := m.Snapshot()
	other.live = &ExchangeManager{currentProvider: config.ExchangeBinanceTH, apiKeys: other.apiKeys}
	if _, err := other.PlaceOrderWithClientIDOn(context.Background(), config.ExchangeBinance, "BTCUSDT", "BUY", 1, 1, "grid-r-1-"+other.AccountTag("binance")); err == nil || errors.Is(err, ErrOtherKeys) {
		t.Fatalf("a new entry went to the exchange of before: %v", err)
	}
	if _, err := snap.PlaceOrderWithClientIDOn(context.Background(), config.ExchangeBinance, "BTCUSDT", "BUY", 1, 1, "grid-r-1-"+accountTag("one", false)); !errors.Is(err, ErrOtherKeys) {
		t.Fatalf("replaced keys still place orders: %v", err)
	}
	if m.ConfigureExchange("binance_th", "k", "s", true) == nil {
		t.Fatal("Binance TH has no testnet")
	}
}

// Removing keys waits for the order being sent; after it no order goes out with them.
func TestKeysAreNotRemovedWhileAnOrderIsSent(t *testing.T) {
	m := &ExchangeManager{apiKeys: map[string]*config.ExchangeAPIKey{}}
	if err := m.ConfigureExchange("binance", "one", "s", false); err != nil {
		t.Fatal(err)
	}
	m.sending.RLock() // what a placement holds
	removed := make(chan error, 1)
	go func() { removed <- m.DeleteExchange("binance") }()
	select {
	case <-removed:
		t.Fatal("removed during a placement")
	case <-time.After(50 * time.Millisecond):
	}
	if m.AccountTag("binance") == "" {
		t.Fatal("the keys are gone during a placement")
	}
	m.sending.RUnlock()
	if err := <-removed; err != nil || m.AccountTag("binance") != "" {
		t.Fatalf("err=%v tag=%q", err, m.AccountTag("binance"))
	}
}

func TestAnEmptyLookupAnswerIsNoOrder(t *testing.T) {
	resp := httptest.NewRecorder()
	resp.WriteString(`{}`)
	if o, err := classifyLookupResponse(resp.Result(), nil); err == nil || errors.Is(err, ErrOrderNotFound) {
		t.Fatalf("order=%v err=%v", o, err)
	}
}

// Without a connection nothing was sent: the caller may send the order again.
func TestAnOrderWithoutAConnectionWasNotSent(t *testing.T) {
	dial := &url.Error{Op: "Post", Err: &net.OpError{Op: "dial", Err: errors.New("refused")}}
	if _, err := classifyOrderResponse(nil, dial); err == nil || IsOrderStateUnknown(err) {
		t.Fatalf("dial: %v", err)
	}
	read := &url.Error{Op: "Post", Err: &net.OpError{Op: "read", Err: errors.New("reset")}}
	if _, err := classifyOrderResponse(nil, read); !IsOrderStateUnknown(err) {
		t.Fatalf("read: %v", err)
	}
}

// What a cancel answered is enough when the order cannot be read afterwards.
func TestACancelAnswerOutlivesAFailedLookup(t *testing.T) {
	a := newTestTHAdapter(t, func(w http.ResponseWriter, r *http.Request) {
		if r.Method == http.MethodDelete {
			w.Write([]byte(`{"orderId":77,"status":"CANCELED","side":"SELL","executedQty":"0.4"}`))
			return
		}
		w.WriteHeader(http.StatusInternalServerError)
	})
	m := &ExchangeManager{binanceTHAdapter: a}
	const id = "grid-final-1"
	if _, err := m.LookupOrderByClientIDOn(context.Background(), config.ExchangeBinanceTH, "FINTHB", id, time.Now()); err == nil {
		t.Fatal("found")
	}
	if err := m.CancelOrderByClientIDOn(context.Background(), config.ExchangeBinanceTH, "FINTHB", id, time.Now()); err != nil {
		t.Fatal(err)
	}
	report, err := m.LookupOrderByClientIDOn(context.Background(), config.ExchangeBinanceTH, "FINTHB", id, time.Now())
	if err != nil || report.Status != "CANCELED" || report.ExecutedQty != 0.4 {
		t.Fatalf("report=%+v err=%v", report, err)
	}
	// It proves nothing about other keys.
	tagged := "grid-final-2-" + accountTag("old", false)
	m.apiKeys = map[string]*config.ExchangeAPIKey{"binance_th": {APIKey: "new"}}
	noteFinal("FINTHB", tagged, Order{OrderID: 78, Status: "CANCELED", ExecutedQty: "0.4"})
	if report, err := m.LookupOrderByClientIDOn(context.Background(), config.ExchangeBinanceTH, "FINTHB", tagged, time.Now()); err == nil {
		t.Fatalf("found with other keys: %+v", report)
	}
}
