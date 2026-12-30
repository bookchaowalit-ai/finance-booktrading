package exchange

import (
	"context"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"strconv"
	"strings"
	"testing"
	"time"

	"trading-bot-system/backend/internal/adapter/exchange/bitkub"
	"trading-bot-system/backend/internal/config"
)

// fakeBitkubServer answers place-bid with a 502 after "accepting" the order,
// then reports it as open and filled. No signature check here; the bitkub
// package tests cover signing.
func fakeBitkubServer(t *testing.T, filled bool) (*ExchangeManager, *[]string) {
	t.Helper()
	var calls []string
	var clientID string
	placedAt := time.Now().UnixMilli()
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls = append(calls, r.URL.Path)
		switch r.URL.Path {
		case "/api/v3/market/place-bid":
			b := make([]byte, 512)
			n, _ := r.Body.Read(b)
			if i := strings.Index(string(b[:n]), `"client_id":"`); i >= 0 {
				rest := string(b[i+len(`"client_id":"`) : n])
				clientID = rest[:strings.Index(rest, `"`)]
			}
			w.WriteHeader(http.StatusBadGateway)
		case "/api/v3/market/my-open-orders":
			w.Write([]byte(`{"error":0,"result":[{"id":"55","side":"buy","client_id":"` + clientID + `","ts":` + strconv.FormatInt(placedAt, 10) + `}]}`))
		case "/api/v3/market/my-order-history":
			w.Write([]byte(`{"error":0,"result":[]}`))
		case "/api/v3/market/order-info":
			status, got := "unfilled", "0"
			if filled {
				status, got = "filled", "1000"
			}
			w.Write([]byte(`{"error":0,"result":{"amount":1000,"rate":1000000,"filled":` + got + `,"status":"` + status + `"}}`))
		case "/api/v3/market/cancel-order":
			w.Write([]byte(`{"error":0}`))
		default:
			w.WriteHeader(http.StatusNotFound)
		}
	}))
	t.Cleanup(srv.Close)
	c := bitkub.NewClient("dummy-key", "dummy-secret", false)
	c.BaseURL = srv.URL
	return &ExchangeManager{currentProvider: config.ExchangeBitkub, bitkubClient: c}, &calls
}

func TestBitkubUnknownOrderIsReconciledByClientID(t *testing.T) {
	m, calls := fakeBitkubServer(t, true)
	ctx := context.Background()
	since := time.Now()
	_, err := m.PlaceOrderWithClientID(ctx, "THB_BTC", "BUY", 0.001, 1_000_000, "grid-bk-1")
	if !IsOrderStateUnknown(err) {
		t.Fatalf("502 must be an unknown outcome, got %v", err)
	}
	r, err := m.LookupOrderByClientIDSince(ctx, "THB_BTC", "grid-bk-1", since)
	if err != nil || r.Status != "FILLED" || r.ExecutedQty != 0.001 || r.OrderID != 55 {
		t.Fatalf("lookup = %+v, %v", r, err)
	}
	for _, p := range *calls {
		if p == "/api/v3/market/place-bid" {
			continue
		}
		if strings.Contains(p, "place-") {
			t.Fatalf("lookup must never place an order: %v", *calls)
		}
	}
	if _, err := m.LookupOrderByClientIDSince(ctx, "THB_BTC", "grid-bk-2", since); !errors.Is(err, ErrOrderNotFound) {
		t.Fatalf("err = %v, want ErrOrderNotFound", err)
	}
}

func TestBitkubLookupNeedsSubmissionTime(t *testing.T) {
	m, _ := fakeBitkubServer(t, false)
	if _, err := m.LookupOrderByClientID(context.Background(), "THB_BTC", "grid-bk-3"); err == nil || errors.Is(err, ErrOrderNotFound) {
		t.Fatalf("a lookup without a window must not prove absence, got %v", err)
	}
}

func TestBitkubBuyNeedsPrice(t *testing.T) {
	m, calls := fakeBitkubServer(t, false)
	if _, err := m.PlaceOrderWithClientID(context.Background(), "THB_BTC", "BUY", 1, 0, "grid-bk-4"); err == nil || IsOrderStateUnknown(err) {
		t.Fatalf("market buy without a price must be rejected locally, got %v", err)
	}
	if len(*calls) != 0 {
		t.Fatalf("nothing may be sent: %v", *calls)
	}
}

func TestBitkubCancelByClientID(t *testing.T) {
	m, calls := fakeBitkubServer(t, false)
	ctx := context.Background()
	since := time.Now()
	_, _ = m.PlaceOrderWithClientID(ctx, "THB_BTC", "BUY", 0.001, 1_000_000, "grid-bk-5")
	if err := m.CancelOrderByClientID(ctx, "THB_BTC", "grid-bk-5", since); err != nil {
		t.Fatal(err)
	}
	if last := (*calls)[len(*calls)-1]; last != "/api/v3/market/cancel-order" {
		t.Fatalf("calls = %v", *calls)
	}
	if err := m.CancelOrderByClientID(ctx, "THB_BTC", "grid-bk-6", since); !errors.Is(err, ErrOrderNotFound) {
		t.Fatalf("err = %v, want ErrOrderNotFound", err)
	}
	if err := m.CancelOrderByClientID(ctx, "THB_BTC", "grid-bk-5", time.Time{}); err == nil {
		t.Fatal("a Bitkub cancel without a window must fail")
	}
}

// Bitkub gives the order's ID when it accepts it. Later its state is read by
// that ID, also while neither the open orders nor the history show it.
func TestBitkubAcceptedOrderIsReadByItsID(t *testing.T) {
	status, cancels := "unfilled", 0
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/api/v3/market/place-ask":
			w.Write([]byte(`{"error":0,"result":{"id":"501"}}`))
		case "/api/v3/market/order-info":
			if q := r.URL.Query(); q.Get("id") != "501" || q.Get("sd") != "sell" {
				t.Errorf("query = %v", q)
			}
			w.Write([]byte(`{"error":0,"result":{"id":"501","amount":"1","rate":100,"filled":0.4,"status":"` + status + `","history":[]}}`))
		case "/api/v3/market/cancel-order":
			cancels++
			w.Write([]byte(`{"error":0}`))
		default: // open orders and history know nothing
			w.Write([]byte(`{"error":0,"result":[]}`))
		}
	}))
	defer srv.Close()
	c := bitkub.NewClient("k", "s", false)
	c.BaseURL = srv.URL
	m := &ExchangeManager{currentProvider: config.ExchangeBitkub, bitkubClient: c}
	ctx, since := context.Background(), time.Now()
	if _, err := m.PlaceOrderWithClientID(ctx, "THB_BTC", "SELL", 1, 0, "grid-bk-id"); err != nil {
		t.Fatal(err)
	}
	if err := m.CancelOrderByClientID(ctx, "THB_BTC", "grid-bk-id", since); err != nil || cancels != 1 {
		t.Fatalf("cancel = %v, sent %d", err, cancels)
	}
	status = "cancelled"
	r, err := m.LookupOrderByClientIDSince(ctx, "THB_BTC", "grid-bk-id", since)
	if err != nil || r.Status != "CANCELED" || r.ExecutedQty != 0.4 {
		t.Fatalf("report = %+v, %v", r, err)
	}
	if err := m.CancelOrderByClientID(ctx, "THB_BTC", "grid-bk-id", since); !errors.Is(err, ErrOrderNotFound) || cancels != 1 {
		t.Fatalf("cancel of a final order = %v, sent %d", err, cancels)
	}
}

// A sell whose answer was lost and that is in neither list may still have gone
// through: the coins it took say so. Only an untouched balance proves it absent.
func TestBitkubLostSellIsNotCalledAbsentWhenTheCoinsAreGone(t *testing.T) {
	free, balanceDown, open := "2", false, "[]"
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch {
		case r.URL.Path == "/api/v3/market/place-ask":
			w.WriteHeader(http.StatusBadGateway)
		case strings.Contains(r.URL.Path, "balances"):
			if balanceDown {
				w.WriteHeader(http.StatusBadGateway)
				return
			}
			w.Write([]byte(`{"code":"0","data":[{"symbol":"BTC","available":"` + free + `"}]}`))
		case strings.Contains(r.URL.Path, "my-open-orders"):
			w.Write([]byte(`{"error":0,"result":` + open + `}`))
		default:
			w.Write([]byte(`{"error":0,"result":[]}`))
		}
	}))
	defer srv.Close()
	c := bitkub.NewClient("k", "s", false)
	c.BaseURL = srv.URL
	m := &ExchangeManager{currentProvider: config.ExchangeBitkub, bitkubClient: c}
	ctx, since := context.Background(), time.Now()
	sell := func(id string) {
		if _, err := m.PlaceOrderWithClientID(ctx, "THB_BTC", "SELL", 1, 0, id); !IsOrderStateUnknown(err) {
			t.Fatalf("place = %v", err)
		}
	}
	absent := func(id string) bool {
		_, err := m.LookupOrderByClientIDSince(ctx, "THB_BTC", id, since)
		if err == nil {
			t.Fatal("found an order that is in neither list")
		}
		return errors.Is(err, ErrOrderNotFound)
	}
	sell("grid-lost-1")
	if !absent("grid-lost-1") {
		t.Fatal("the coins are all there: the order never arrived")
	}
	free = "1"
	if absent("grid-lost-1") {
		t.Fatal("the coins are gone: it must stay pending")
	}
	balanceDown = true
	if absent("grid-lost-1") {
		t.Fatal("no balance, no proof")
	}
	sell("grid-lost-2") // the balance before it is not known either
	balanceDown = false
	if absent("grid-lost-2") {
		t.Fatal("nothing to compare with, no proof")
	}
	since = since.Add(-11 * time.Minute) // longer than a fill stays out of the history
	if !absent("grid-lost-2") {
		t.Fatal("a stop-loss must not wait for ever")
	}
	// Just the coins of the sell are gone: it was sold, so nothing is sent again.
	r, err := m.LookupOrderByClientIDSince(ctx, "THB_BTC", "grid-lost-1", since)
	if err != nil || r.Status != "FILLED" || r.ExecutedQty != 1 {
		t.Fatalf("report = %+v, %v", r, err)
	}
	// Another sell holds those coins: this one never arrived.
	open = `[{"id":"9","side":"sell","amount":"1","client_id":"manual"}]`
	if !absent("grid-lost-1") {
		t.Fatal("coins locked by another order are not a fill")
	}
	free = "0" // both
	if r, err = m.LookupOrderByClientIDSince(ctx, "THB_BTC", "grid-lost-1", since); err != nil || r.Status != "FILLED" {
		t.Fatalf("report = %+v, %v", r, err)
	}
	open = "[]"
	free = "1.5" // another amount left the wallet
	if !absent("grid-lost-1") {
		t.Fatal("a withdrawal must not block the stop-loss")
	}
}

// Stopping the bot during the balance read before a sell: nothing was sent, so
// there is no order to look for.
func TestBitkubSellCanceledBeforeItIsSentIsNotUnknown(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if strings.Contains(r.URL.Path, "place-") {
			t.Error("order sent after the stop")
		}
		cancel()
		w.Write([]byte(`{"code":"0","data":[{"symbol":"BTC","available":"2"}]}`))
	}))
	defer srv.Close()
	c := bitkub.NewClient("k", "s", false)
	c.BaseURL = srv.URL
	m := &ExchangeManager{currentProvider: config.ExchangeBitkub, bitkubClient: c}
	if _, err := m.PlaceOrderWithClientID(ctx, "THB_BTC", "SELL", 1, 0, "grid-stop-1"); err == nil || IsOrderStateUnknown(err) {
		t.Fatalf("err = %v, want a definite failure", err)
	}
}

// Should the rest of a partly filled order get another ID, the open orders name
// it: that one is canceled, not the ID from the placement.
func TestBitkubCancelsTheOrderThatIsOpenNow(t *testing.T) {
	canceled := ""
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/api/v3/market/place-bid":
			w.Write([]byte(`{"error":0,"result":{"id":"700"}}`))
		case "/api/v3/market/my-open-orders":
			w.Write([]byte(`{"error":0,"result":[{"id":"701","side":"buy","client_id":"grid-re-1"}]}`))
		case "/api/v3/market/order-info":
			w.Write([]byte(`{"error":0,"result":{"amount":1000,"rate":1000000,"filled":400,"status":"unfilled"}}`))
		case "/api/v3/market/cancel-order":
			b, _ := io.ReadAll(r.Body)
			canceled = string(b)
			w.Write([]byte(`{"error":0}`))
		default:
			w.Write([]byte(`{"error":0,"result":[]}`))
		}
	}))
	defer srv.Close()
	c := bitkub.NewClient("k", "s", false)
	c.BaseURL = srv.URL
	m := &ExchangeManager{currentProvider: config.ExchangeBitkub, bitkubClient: c}
	ctx, since := context.Background(), time.Now()
	if _, err := m.PlaceOrderWithClientID(ctx, "THB_BTC", "BUY", 0.001, 1_000_000, "grid-re-1"); err != nil {
		t.Fatal(err)
	}
	if err := m.CancelOrderByClientID(ctx, "THB_BTC", "grid-re-1", since); err != nil || !strings.Contains(canceled, `"701"`) {
		t.Fatalf("canceled %s, %v", canceled, err)
	}
}

// Keys removed while the balance is read before a sell are not used for it.
func TestBitkubSellIsNotSentWithRemovedKeys(t *testing.T) {
	m := &ExchangeManager{currentProvider: config.ExchangeBitkub}
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if strings.Contains(r.URL.Path, "place-") {
			t.Error("order sent with removed keys")
		}
		m.mu.Lock()
		m.bitkubClient = nil
		m.mu.Unlock()
		w.Write([]byte(`{"code":"0","data":[{"symbol":"BTC","available":"2"}]}`))
	}))
	defer srv.Close()
	c := bitkub.NewClient("k", "s", false)
	c.BaseURL = srv.URL
	m.bitkubClient = c
	if _, err := m.PlaceOrderWithClientID(context.Background(), "THB_BTC", "SELL", 1, 0, "grid-rm-1"); err == nil || IsOrderStateUnknown(err) {
		t.Fatalf("err = %v, want a definite failure", err)
	}
}
