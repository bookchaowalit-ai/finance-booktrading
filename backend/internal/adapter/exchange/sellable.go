package exchange

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"math"
	"net/http"
	"net/url"
	"strconv"
	"strings"

	"trading-bot-system/backend/internal/config"
)

// bitkubStep and bitkubMinOrderTHB are Bitkub's amount precision and smallest
// order.
const (
	bitkubStep        = 1e-8
	bitkubMinOrderTHB = 10
)

// sellRules is what an exchange accepts as the quantity of a market sell.
// Zero means no limit.
type sellRules struct {
	base        string
	step        float64
	minQty      float64
	maxQty      float64
	minNotional float64
}

// SellableQuantity returns how much of a position of quantity can be sold at
// market on provider right now, and the smallest quantity the exchange accepts
// at price: a rest below it cannot be sold.
//
// It is never more than quantity. It can be less: part of the coins can be
// locked in another order, an order has a maximum size, and quantities have to
// be a multiple of the lot step.
func (m *ExchangeManager) SellableQuantity(ctx context.Context, provider config.ExchangeProvider, symbol string, quantity, price float64) (sellable, smallest float64, err error) {
	m.mu.RLock()
	executor := m.binanceExecutor
	thAdapter := m.binanceTHAdapter
	bk := m.bitkubClient
	m.mu.RUnlock()

	var rules sellRules
	var balances []Balance
	free := 0.0
	switch provider {
	case config.ExchangeBinance:
		if executor == nil {
			return 0, 0, fmt.Errorf("Binance order executor not initialized")
		}
		if rules, err = fetchSellRules(ctx, executor.httpClient, executor.baseURL+executor.apiRoot()+"/exchangeInfo", symbol); err != nil {
			return 0, 0, err
		}
		balances, err = m.getBinanceBalances(ctx)
	case config.ExchangeBinanceTH:
		if thAdapter == nil {
			return 0, 0, fmt.Errorf("Binance TH adapter not initialized")
		}
		if rules, err = fetchSellRules(ctx, thAdapter.httpClient, thAdapter.baseURL+"/api/v1/exchangeInfo", symbol); err != nil {
			return 0, 0, err
		}
		balances, err = thAdapter.GetBalances(ctx)
	case config.ExchangeBitkub:
		if bk == nil {
			return 0, 0, fmt.Errorf("Bitkub client not initialized")
		}
		rules = sellRules{base: bitkubBase(symbol), step: bitkubStep, minNotional: bitkubMinOrderTHB}
		free, err = bk.AvailableV3(ctx, rules.base)
	default:
		return 0, 0, fmt.Errorf("unsupported exchange: %s", provider)
	}
	if err != nil {
		return 0, 0, err
	}
	for _, b := range balances {
		if strings.EqualFold(b.Currency, rules.base) {
			free += b.Free
		}
	}

	sellable, smallest = rules.fit(math.Min(quantity, free), price)
	return sellable, smallest, nil
}

// fit returns the largest quantity up to quantity that the rules allow, and
// the smallest one they allow at price.
func (r sellRules) fit(quantity, price float64) (sellable, smallest float64) {
	smallest = math.Max(r.step, r.minQty)
	if price > 0 {
		smallest = math.Max(smallest, r.minNotional/price)
	}
	if r.maxQty > 0 {
		quantity = math.Min(quantity, r.maxQty)
	}
	sellable = floorToStep(quantity, r.step)
	if sellable < r.minQty {
		sellable = 0
	}
	return sellable, smallest
}

// bitkubBase is the coin of a Bitkub symbol ("BTC_THB", "THB_BTC", "BTCTHB").
func bitkubBase(symbol string) string {
	s := strings.ToUpper(symbol)
	return strings.Trim(strings.TrimSuffix(strings.TrimPrefix(s, "THB_"), "THB"), "_")
}

// floorToStep rounds quantity down to a multiple of step, which itself has at
// most 8 decimals.
func floorToStep(quantity, step float64) float64 {
	// The small addition absorbs float noise (0.3/0.1 = 2.9999...), which
	// grows with the number of steps.
	steps := quantity / step
	n := math.Floor(steps + 1e-9 + steps*1e-15)
	if n <= 0 {
		return 0
	}
	// Through text, so 3*0.1 is sent as 0.3 and not 0.30000000000000004.
	floored, err := strconv.ParseFloat(strconv.FormatFloat(n*step, 'f', 8, 64), 64)
	if err != nil {
		return 0
	}
	return floored
}

// commonStep is the smallest step that is a multiple of both (0 = no step).
func commonStep(a, b float64) float64 {
	x, y := int64(math.Round(a*1e8)), int64(math.Round(b*1e8))
	if x <= 0 {
		return b
	}
	if y <= 0 {
		return a
	}
	g, r := x, y
	for r != 0 {
		g, r = r, g%r
	}
	return float64(x/g*y) / 1e8
}

// fetchSellRules reads a symbol's coin and the filters a market sell has to
// pass from a Binance-style exchangeInfo endpoint (public, no key).
func fetchSellRules(ctx context.Context, client *http.Client, endpoint, symbol string) (sellRules, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, endpoint+"?symbol="+url.QueryEscape(symbol), nil)
	if err != nil {
		return sellRules{}, err
	}
	resp, err := client.Do(req)
	if err != nil {
		return sellRules{}, fmt.Errorf("exchange info: %w", err)
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(resp.Body)
	if err != nil {
		return sellRules{}, fmt.Errorf("exchange info: %w", err)
	}
	if resp.StatusCode != http.StatusOK {
		return sellRules{}, fmt.Errorf("exchange info: HTTP %d", resp.StatusCode)
	}
	var info struct {
		Symbols []struct {
			Symbol    string `json:"symbol"`
			BaseAsset string `json:"baseAsset"`
			Filters   []struct {
				FilterType       string `json:"filterType"`
				StepSize         string `json:"stepSize"`
				MinQty           string `json:"minQty"`
				MaxQty           string `json:"maxQty"`
				MinNotional      string `json:"minNotional"`
				ApplyToMarket    bool   `json:"applyToMarket"`
				ApplyMinToMarket bool   `json:"applyMinToMarket"`
			} `json:"filters"`
		} `json:"symbols"`
	}
	if err := json.Unmarshal(body, &info); err != nil {
		return sellRules{}, fmt.Errorf("exchange info: %w", err)
	}
	for _, s := range info.Symbols {
		if s.Symbol != symbol {
			continue
		}
		rules := sellRules{base: s.BaseAsset}
		hasLot := false
		for _, f := range s.Filters {
			switch f.FilterType {
			case "LOT_SIZE", "MARKET_LOT_SIZE":
				step, maxQty := decimal(f.StepSize), decimal(f.MaxQty)
				if f.FilterType == "LOT_SIZE" && step > 0 {
					hasLot = true
				}
				rules.step = commonStep(rules.step, step)
				rules.minQty = math.Max(rules.minQty, decimal(f.MinQty))
				if maxQty > 0 && (rules.maxQty == 0 || maxQty < rules.maxQty) {
					rules.maxQty = maxQty
				}
			case "MIN_NOTIONAL", "NOTIONAL":
				if f.ApplyToMarket || f.ApplyMinToMarket {
					rules.minNotional = math.Max(rules.minNotional, decimal(f.MinNotional))
				}
			}
		}
		if hasLot && rules.base != "" {
			return rules, nil
		}
	}
	return sellRules{}, fmt.Errorf("exchange info: no lot size for %s", symbol)
}

// decimal parses a filter value; an absent one is 0.
func decimal(text string) float64 {
	v, err := strconv.ParseFloat(text, 64)
	if err != nil {
		return 0
	}
	return v
}
