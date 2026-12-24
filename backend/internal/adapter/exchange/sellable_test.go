package exchange

import (
	"context"
	"net/http"
	"testing"

	"trading-bot-system/backend/internal/config"
)

func TestFloorToStep(t *testing.T) {
	cases := []struct {
		quantity float64
		step     string
		want     float64
	}{
		{0.3, "0.1", 0.3},
		{0.1 + 0.2, "0.10000000", 0.3},
		{0.00998, "0.000010", 0.00998},
		{0.00999001, "0.000010", 0.00999},
		{0.00000999, "0.000010", 0},
		{12.9, "1.00000000", 12},
		{0.123456789, "", 0.12345678},
	}
	for _, c := range cases {
		got, _, err := floorToStep(c.quantity, c.step)
		if err != nil || got != c.want {
			t.Errorf("floorToStep(%v, %q) = %v, %v; want %v", c.quantity, c.step, got, err, c.want)
		}
	}
	if _, _, err := floorToStep(1, "0"); err == nil {
		t.Error("a zero step must be refused")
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

	qty, step, err := m.SellableQuantity(ctx, config.ExchangeBinanceTH, "BTCTHB", 0.01)
	if err != nil || qty != 0.00999 || step != 0.00001 {
		t.Fatalf("after the fee: qty=%v step=%v err=%v", qty, step, err)
	}
	free = "5"
	if qty, _, _ = m.SellableQuantity(ctx, config.ExchangeBinanceTH, "BTCTHB", 0.01); qty != 0.01 {
		t.Fatalf("the owner's other coins must not be sold: qty=%v", qty)
	}
	if _, _, err = m.SellableQuantity(ctx, config.ExchangeBinanceTH, "ETHTHB", 1); err == nil {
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
