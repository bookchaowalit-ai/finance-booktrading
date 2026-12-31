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
	"sync"
	"sync/atomic"
	"time"

	"trading-bot-system/backend/internal/config"
	"trading-bot-system/backend/internal/logger"
)

// sellRules is what an exchange accepts as the quantity of a sell. Zero means
// no limit.
type sellRules struct {
	base   string
	step   float64
	minQty float64
	maxQty float64
	least  float64 // that any order can sell; a market order may need more
}

// SellableQuantity returns how much of a position of quantity can be sold on
// provider right now, by a market or a limit order, and the smallest quantity
// the exchange accepts in any order: a rest below it can never be sold. One that
// is only too small for a market order can still be sold by hand. A minimum order
// value is not part of it, because that changes with the price.
//
// owned is all of the coin on the account, free or locked, -1 when not known.
//
// It is never more than quantity. It can be less: part of the coins can be
// locked in another order, an order has a maximum size, and quantities have to
// be a multiple of the lot step. When the free balance cannot be read, all of
// quantity counts as free.
//
// With an error, sellable is a guess to try (see guessSize), and owned is only
// known (not -1) to say that nothing is free now.
func (m *ExchangeManager) SellableQuantity(ctx context.Context, provider config.ExchangeProvider, symbol string, quantity float64, market bool) (sellable, smallest, owned float64, err error) {
	m.mu.RLock()
	executor := m.binanceExecutor
	thAdapter := m.binanceTHAdapter
	m.mu.RUnlock()

	var rules sellRules
	var balances []Balance
	free := 0.0
	owned = -1
	switch provider {
	case config.ExchangeBinance:
		if executor == nil {
			return 0, 0, -1, fmt.Errorf("Binance order executor not initialized")
		}
		if rules, err = fetchSellRules(ctx, executor.httpClient, executor.baseURL+executor.apiRoot()+"/exchangeInfo", symbol, market); err != nil {
			free, known := freeAtMost(quantity, symbol, func() ([]Balance, error) { return m.getBinanceBalances(ctx) })
			return guessSize(symbol, free), 0, known, err
		}
		balances, err = m.getBinanceBalances(ctx)
	case config.ExchangeBinanceTH:
		if thAdapter == nil {
			return 0, 0, -1, fmt.Errorf("Binance TH adapter not initialized")
		}
		if rules, err = fetchSellRules(ctx, thAdapter.httpClient, thAdapter.baseURL+"/api/v1/exchangeInfo", symbol, market); err != nil {
			free, known := freeAtMost(quantity, symbol, func() ([]Balance, error) { return thAdapter.GetBalances(ctx) })
			return guessSize(symbol, free), 0, known, err
		}
		balances, err = thAdapter.GetBalances(ctx)
	case config.ExchangeBitkub:
		return quantity, 0, -1, nil // no exit rules there (see exit_rules.go)
	default:
		return 0, 0, -1, fmt.Errorf("unsupported exchange: %s", provider)
	}
	if err != nil {
		// The lot rules still hold: an exit that ignores them is refused on
		// every retry for as long as the balance cannot be read.
		logger.Warn("Free balance not known, sizing the exit by the position", "symbol", symbol, "provider", provider, "error", withoutURL(err))
		free = quantity
	} else {
		owned = 0
	}
	for _, b := range balances {
		if strings.EqualFold(b.Currency, rules.base) {
			free += b.Free
			owned += b.Free + b.Locked
		}
	}

	return rules.fit(math.Min(quantity, free)), rules.least, owned, nil
}

// quoteCoins end the symbols traded here, longer ones first.
var quoteCoins = []string{"FDUSD", "USDT", "USDC", "BUSD", "THB", "BTC", "ETH", "BNB"}

// freeAtMost is quantity, or what is free of the symbol's coin when that is less:
// without lot rules the coin is known by the symbol only. A part that is locked
// must not keep the rest from being sold. owned is -1, or known when nothing is free.
func freeAtMost(quantity float64, symbol string, read func() ([]Balance, error)) (free, owned float64) {
	base := ""
	for _, quote := range quoteCoins {
		if coin, ok := strings.CutSuffix(symbol, quote); ok && coin != "" {
			base = coin
			break
		}
	}
	balances, err := read()
	if base == "" || err != nil {
		return quantity, -1
	}
	for _, b := range balances {
		if strings.EqualFold(b.Currency, base) {
			free += b.Free
			owned += b.Free + b.Locked
		}
	}
	if free > 0 {
		return math.Min(quantity, free), -1
	}
	return 0, owned
}

// fit returns the largest quantity up to quantity that the rules allow.
func (r sellRules) fit(quantity float64) float64 {
	if r.maxQty > 0 && quantity > r.maxQty {
		// In halves near the end, so that the last one is not too small to sell.
		quantity = math.Min(math.Max(quantity/2, r.step), r.maxQty)
	}
	sellable := floorToStep(quantity, r.step)
	if sellable < r.minQty {
		return 0
	}
	return sellable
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

// knownRules are the last rules read, by endpoint, symbol and order type. They
// hardly ever change, and a stop must not wait for exchangeInfo to answer.
var knownRules sync.Map

// ruleMisses counts, by symbol, how often no rules at all were known.
var ruleMisses sync.Map

// guessSize rounds quantity down to fewer decimals on every call: the exchange
// refuses a size that is no multiple of the lot step, and the caller tries again.
func guessSize(symbol string, quantity float64) float64 {
	n, _ := ruleMisses.LoadOrStore(symbol, new(atomic.Int64))
	decimals := []int{8, 6, 5, 4, 3, 2, 1, 0}
	at := int(n.(*atomic.Int64).Add(1)-1) % len(decimals)
	if size := floorToStep(quantity, math.Pow10(-decimals[at])); size > 0 {
		return size
	}
	n.(*atomic.Int64).Store(1) // too coarse: from the start again
	return floorToStep(quantity, 1e-8)
}

// fetchSellRules is readSellRules, or what it last returned when it fails now.
func fetchSellRules(ctx context.Context, client *http.Client, endpoint, symbol string, market bool) (sellRules, error) {
	key := fmt.Sprintf("%s %s %v", endpoint, symbol, market)
	known, ok := knownRules.Load(key)
	if ok {
		// A stop that has rules to go by does not wait long for newer ones.
		var cancel context.CancelFunc
		ctx, cancel = context.WithTimeout(ctx, 2*time.Second)
		defer cancel()
	}
	rules, err := readSellRules(ctx, client, endpoint, symbol, market)
	if err == nil {
		knownRules.Store(key, rules)
		return rules, nil
	}
	if ok {
		logger.Warn("Lot rules not read, using the last known ones", "symbol", symbol, "error", withoutURL(err))
		return known.(sellRules), nil
	}
	return sellRules{}, err
}

// readSellRules reads a symbol's coin and the lot filters a sell has to pass
// from a Binance-style exchangeInfo endpoint (public, no key).
// MARKET_LOT_SIZE applies to market orders only.
func readSellRules(ctx context.Context, client *http.Client, endpoint, symbol string, market bool) (sellRules, error) {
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
				FilterType string `json:"filterType"`
				StepSize   string `json:"stepSize"`
				MinQty     string `json:"minQty"`
				MaxQty     string `json:"maxQty"`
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
			if f.FilterType != "LOT_SIZE" && (f.FilterType != "MARKET_LOT_SIZE" || !market) {
				continue
			}
			step, maxQty := decimal(f.StepSize), decimal(f.MaxQty)
			if f.FilterType == "LOT_SIZE" && step > 0 {
				hasLot = true
				rules.least = math.Max(step, decimal(f.MinQty))
			}
			rules.step = commonStep(rules.step, step)
			rules.minQty = math.Max(rules.minQty, decimal(f.MinQty))
			if maxQty > 0 && (rules.maxQty == 0 || maxQty < rules.maxQty) {
				rules.maxQty = maxQty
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
