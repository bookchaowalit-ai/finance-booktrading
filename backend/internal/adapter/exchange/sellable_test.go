package exchange

import (
	"context"
	"math"
	"net/http"
	"net/http/httptest"
	"testing"

	"trading-bot-system/backend/internal/adapter/exchange/bitkub"
	"trading-bot-system/backend/internal/config"
)

func TestFloorToStep(t *testing.T) {
	cases := []struct {
		quantity float64
		step     float64
		want     float64
	}{
		{0.3, 0.1, 0.3},
		{0.30000000000000004, 0.1, 0.3},
		{0.00998, 0.00001, 0.00998},
		{0.00999001, 0.00001, 0.00999},
		{0.00000999, 0.00001, 0},
		{12.9, 1, 12},
		{0.123456789, bitkubStep, 0.12345678},
	}
	for _, c := range cases {
		if got := floorToStep(c.quantity, c.step); got != c.want {
			t.Errorf("floorToStep(%v, %v) = %v; want %v", c.quantity, c.step, got, c.want)
		}
	}
}

// A market sell has to pass LOT_SIZE and MARKET_LOT_SIZE.
func TestSellableQuantityFollowsTheMarketLotSize(t *testing.T) {
	a := newTestTHAdapter(t, func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/api/v1/exchangeInfo" {
			w.Write([]byte(`{"symbols":[{"symbol":"BTCTHB","baseAsset":"BTC","filters":[
				{"filterType":"LOT_SIZE","minQty":"0.01","maxQty":"9000","stepSize":"0.01"},
				{"filterType":"MARKET_LOT_SIZE","minQty":"0.1","maxQty":"50","stepSize":"0.1"}]}]}`))
			return
		}
		w.Write([]byte(`{"balances":[{"asset":"BTC","free":"1000","locked":"0"}]}`))
	})
	m := &ExchangeManager{binanceTHAdapter: a}
	cases := []struct {
		quantity       float64
		market         bool
		want, smallest float64
	}{
		{120, true, 50, 0.1},
		{1.29, true, 1.2, 0.1},
		{0.09, true, 0, 0.1},
		{120, false, 120, 0.01}, // a limit order only has to pass LOT_SIZE
		{1.29, false, 1.29, 0.01},
	}
	for _, c := range cases {
		qty, smallest, err := m.SellableQuantity(context.Background(), config.ExchangeBinanceTH, "BTCTHB", c.quantity, c.market)
		if err != nil || qty != c.want || smallest != c.smallest {
			t.Errorf("%v market=%v: qty=%v smallest=%v err=%v; want %v, %v", c.quantity, c.market, qty, smallest, err, c.want, c.smallest)
		}
	}
	if got := commonStep(0.02, 0.05); got != 0.1 {
		t.Errorf("commonStep = %v", got)
	}
	if got := commonStep(0.001, 0); got != 0.001 {
		t.Errorf("commonStep without a market step = %v", got)
	}
}

func TestSellableQuantityOnBitkubReadsTheV4Balances(t *testing.T) {
	var data string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodGet || r.URL.Path != "/api/v4/wallet/balances" {
			t.Errorf("unexpected %s %s", r.Method, r.URL.Path)
		}
		w.Write([]byte(`{"code":"0","message":"success","data":` + data + `}`))
	}))
	defer srv.Close()
	c := bitkub.NewClient("dummy-key", "dummy-secret", false)
	c.BaseURL = srv.URL
	m := &ExchangeManager{bitkubClient: c}
	for _, data = range []string{
		`[{"symbol":"THB","available":"900"},{"symbol":"BTC","available":"0.4","reserved":"1"}]`,
		`{"items":[{"symbol":"BTC","available":0.4}]}`,
		`{"BTC":{"available":0.4,"reserved":1}}`,
	} {
		qty, smallest, err := m.SellableQuantity(context.Background(), config.ExchangeBitkub, "THB_BTC", 0.5, true)
		if err != nil || qty != 0.4 || smallest != bitkubStep {
			t.Errorf("%s: qty=%v smallest=%v err=%v", data, qty, smallest, err)
		}
	}
	for _, data = range []string{`[]`, `{"BTC":0.4}`, `[{"symbol":"BTC"}]`} {
		if _, err := c.AvailableBalance(context.Background(), "BTC"); err == nil {
			t.Errorf("%s: an answer without the balance must be an error, not zero", data)
		}
		// The position is still sold, cut to the lot step.
		qty, _, err := m.SellableQuantity(context.Background(), config.ExchangeBitkub, "THB_BTC", 0.123456789, true)
		if err != nil || qty != 0.12345678 {
			t.Errorf("%s: qty=%v err=%v", data, qty, err)
		}
	}
}

// The fee of a buy comes from the order's fills, then from the trade list, and
// is assumed when neither accounts for the order.
func TestBuyFee(t *testing.T) {
	order := func(side, status, fills string) *Order {
		return &Order{OrderID: 7, Side: side, Status: status, ExecutedQty: "1", Fills: []byte(fills)}
	}
	inCoin := `[{"qty":"0.4","commission":"0.0004","commissionAsset":"BTC"},{"qty":"0.6","commission":"0.0006","commissionAsset":"BTC"}]`
	inBNB := `[{"qty":"1","commission":"0.01","commissionAsset":"BNB"}]`
	list := `[{"orderId":6,"qty":"3","commission":"0.003","commissionAsset":"BTC"},{"orderId":7,"qty":"1","commission":"0.002","commissionAsset":"BTC"}]`
	cases := []struct {
		name   string
		order  *Order
		trades string
		want   float64
	}{
		{"fills in the coin", order("BUY", "FILLED", inCoin), "", 0.001},
		{"fee paid in BNB", order("BUY", "FILLED", inBNB), "", 0},
		{"trade list", order("BUY", "CANCELED", ""), list, 0.002},
		{"not reported", order("BUY", "FILLED", ""), "[]", AssumedFeeRate},
		{"still open", order("BUY", "PARTIALLY_FILLED", ""), list, 0},
		{"sell", order("SELL", "FILLED", ""), list, 0},
	}
	for _, c := range cases {
		got := buyFee("BTCUSDT", c.order, func(int64) ([]byte, error) { return []byte(c.trades), nil })
		if math.Abs(got-c.want) > 1e-12 {
			t.Errorf("%s: fee = %v, want %v", c.name, got, c.want)
		}
	}
}

func TestSellableQuantityOnBinanceTH(t *testing.T) {
	free := "0.00999001"
	a := newTestTHAdapter(t, func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/api/v1/exchangeInfo" {
			w.Write([]byte(`{"symbols":[{"symbol":"ETHTHB","baseAsset":"ETH","filters":[]},
				{"symbol":"BTCTHB","baseAsset":"BTC","filters":[{"filterType":"PRICE_FILTER"},{"filterType":"LOT_SIZE","stepSize":"0.000010"}]}]}`))
			return
		}
		w.Write([]byte(`{"balances":[{"asset":"THB","free":"900","locked":"0"},{"asset":"BTC","free":"` + free + `","locked":"0"}]}`))
	})
	m := &ExchangeManager{binanceTHAdapter: a}
	ctx := context.Background()

	qty, step, err := m.SellableQuantity(ctx, config.ExchangeBinanceTH, "BTCTHB", 0.01, true)
	if err != nil || qty != 0.00999 || step != 0.00001 {
		t.Fatalf("after the fee: qty=%v step=%v err=%v", qty, step, err)
	}
	free = "5"
	if qty, _, _ = m.SellableQuantity(ctx, config.ExchangeBinanceTH, "BTCTHB", 0.01, true); qty != 0.01 {
		t.Fatalf("the owner's other coins must not be sold: qty=%v", qty)
	}
	if _, _, err = m.SellableQuantity(ctx, config.ExchangeBinanceTH, "ETHTHB", 1, true); err == nil {
		t.Fatal("a symbol without a lot size must be an error")
	}
}

func TestBitkubBase(t *testing.T) {
	for symbol, want := range map[string]string{"BTC_THB": "BTC", "THB_ETH": "ETH", "btcthb": "BTC"} {
		if got := bitkubBase(symbol); got != want {
			t.Errorf("bitkubBase(%q) = %q, want %q", symbol, got, want)
		}
	}
}
