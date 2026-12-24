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

// SellableQuantity returns how much of a position of quantity can be sold on
// provider right now, and the exchange's lot step (0 = none known).
//
// It is never more than quantity. It can be less: an exchange that takes its
// fee in the coin leaves a little less than was bought, and an order for the
// full amount is then rejected; quantities also have to be a multiple of the
// lot step.
func (m *ExchangeManager) SellableQuantity(ctx context.Context, provider config.ExchangeProvider, symbol string, quantity float64) (sellable, step float64, err error) {
	m.mu.RLock()
	executor := m.binanceExecutor
	thAdapter := m.binanceTHAdapter
	m.mu.RUnlock()

	var base, stepText string
	var balances []Balance
	switch provider {
	case config.ExchangeBinance:
		if executor == nil {
			return 0, 0, fmt.Errorf("Binance order executor not initialized")
		}
		if base, stepText, err = fetchLotStep(ctx, executor.httpClient, executor.baseURL+"/api/v3/exchangeInfo", symbol); err != nil {
			return 0, 0, err
		}
		balances, err = m.getBinanceBalances(ctx)
	case config.ExchangeBinanceTH:
		if thAdapter == nil {
			return 0, 0, fmt.Errorf("Binance TH adapter not initialized")
		}
		if base, stepText, err = fetchLotStep(ctx, thAdapter.httpClient, thAdapter.baseURL+"/api/v1/exchangeInfo", symbol); err != nil {
			return 0, 0, err
		}
		balances, err = thAdapter.GetBalances(ctx)
	case config.ExchangeBitkub:
		base = bitkubBase(symbol)
		balances, err = m.getBitkubBalances()
	default:
		return 0, 0, fmt.Errorf("unsupported exchange: %s", provider)
	}
	if err != nil {
		return 0, 0, err
	}

	free := 0.0
	for _, b := range balances {
		if strings.EqualFold(b.Currency, base) {
			free += b.Free
		}
	}
	return floorToStep(math.Min(quantity, free), stepText)
}

// bitkubBase is the coin of a Bitkub symbol ("BTC_THB", "THB_BTC", "BTCTHB").
func bitkubBase(symbol string) string {
	s := strings.ToUpper(symbol)
	return strings.Trim(strings.TrimSuffix(strings.TrimPrefix(s, "THB_"), "THB"), "_")
}

// floorToStep rounds quantity down to a multiple of step ("" = 8 decimals).
func floorToStep(quantity float64, stepText string) (floored, step float64, err error) {
	decimals := 8
	unit := 1e-8
	if stepText != "" {
		step, err = strconv.ParseFloat(stepText, 64)
		if err != nil || step <= 0 {
			return 0, 0, fmt.Errorf("invalid lot step %q", stepText)
		}
		unit = step
		_, frac, _ := strings.Cut(strings.TrimRight(stepText, "0"), ".")
		decimals = len(frac)
	}
	// The small addition absorbs float noise (0.3/0.1 = 2.9999...).
	n := math.Floor(quantity/unit + 1e-9)
	if n <= 0 {
		return 0, step, nil
	}
	// Through text, so 3*0.1 is sent as 0.3 and not 0.30000000000000004.
	floored, err = strconv.ParseFloat(strconv.FormatFloat(n*unit, 'f', decimals, 64), 64)
	return floored, step, err
}

// fetchLotStep reads a symbol's coin and LOT_SIZE step from a Binance-style
// exchangeInfo endpoint (public, no key).
func fetchLotStep(ctx context.Context, client *http.Client, endpoint, symbol string) (base, step string, err error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, endpoint+"?symbol="+url.QueryEscape(symbol), nil)
	if err != nil {
		return "", "", err
	}
	resp, err := client.Do(req)
	if err != nil {
		return "", "", fmt.Errorf("exchange info: %w", err)
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(resp.Body)
	if err != nil {
		return "", "", fmt.Errorf("exchange info: %w", err)
	}
	if resp.StatusCode != http.StatusOK {
		return "", "", fmt.Errorf("exchange info: HTTP %d", resp.StatusCode)
	}
	var info struct {
		Symbols []struct {
			Symbol    string `json:"symbol"`
			BaseAsset string `json:"baseAsset"`
			Filters   []struct {
				FilterType string `json:"filterType"`
				StepSize   string `json:"stepSize"`
			} `json:"filters"`
		} `json:"symbols"`
	}
	if err := json.Unmarshal(body, &info); err != nil {
		return "", "", fmt.Errorf("exchange info: %w", err)
	}
	for _, s := range info.Symbols {
		if s.Symbol != symbol {
			continue
		}
		for _, f := range s.Filters {
			if f.FilterType == "LOT_SIZE" && s.BaseAsset != "" {
				return s.BaseAsset, f.StepSize, nil
			}
		}
	}
	return "", "", fmt.Errorf("exchange info: no lot size for %s", symbol)
}
