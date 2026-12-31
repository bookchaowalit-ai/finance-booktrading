package http

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"slices"
	"strings"
	"sync"
	"time"
	"trading-bot-system/backend/internal/adapter/exchange"
	"trading-bot-system/backend/internal/config"
	"trading-bot-system/backend/internal/logger"
)

// ExchangeHandler handles exchange-related HTTP requests
type ExchangeHandler struct {
	manager *exchange.ExchangeManager

	// Balance cache — reduces API calls to exchanges
	balanceCache map[string]*cachedBalance
	cacheMu      sync.RWMutex
	cacheTTL     time.Duration

	// strategyUse asks the strategy service what its bots still have on their
	// account; nil refuses every change of it.
	strategyUse func(ctx context.Context, checked OwnerChecked) (StrategyUse, error)
	moving      sync.Mutex // one change of keys at a time

	// traded lists the symbols the bots traded on an exchange; nil refuses to
	// replace main keys without the owner's word.
	traded func(ctx context.Context, exchange string) ([]string, error)
}

// SetTradedSymbols sets where the symbols come from whose open orders are looked at.
func (h *ExchangeHandler) SetTradedSymbols(list func(ctx context.Context, exchange string) ([]string, error)) {
	h.traded = list
}

// mayLeaveMainKeys refuses to take the main keys out of use while orders are open
// with them, or while that cannot be read: the kill switch could never cancel
// those again. Where it cannot be read, the owner can look at the exchange and
// say that none is. Call it with the orders paused.
func (h *ExchangeHandler) mayLeaveMainKeys(ctx context.Context, provider config.ExchangeProvider, ordersClosed bool) error {
	if !h.manager.HasKeys(provider) {
		return nil
	}
	if h.manager.OrderMayAppear(provider) { // nor can the owner see it yet
		return errors.New("nothing changed: an order sent a moment ago with the keys in use may have got no answer and may still open. Try again in a minute")
	}
	// None on record says little: an order can be older than the records.
	unread := errors.New("no traded symbol is on record")
	var symbols []string
	if h.traded != nil {
		if listed, err := h.traded(ctx, string(provider)); err != nil || len(listed) > 0 {
			symbols, unread = listed, err
		}
	}
	for _, symbol := range symbols {
		open, err := h.manager.OpenOrderCount(ctx, provider, symbol)
		if err != nil {
			unread = fmt.Errorf("%s: %w", symbol, err)
		} else if open > 0 {
			return fmt.Errorf("nothing changed: %d orders of %s are open with the keys in use, and the kill switch could not cancel them with others. Cancel them first", open, symbol)
		}
	}
	switch {
	case unread == nil:
		return nil
	case !ordersClosed:
		return fmt.Errorf("nothing changed: the open orders cannot be read with the keys in use: %w. Check at the exchange that no order of the bots is open and confirm that", unread)
	case h.manager.OrderSentLately(provider):
		return errors.New("nothing changed: a bot sent an order with the keys in use within the last 5 minutes, maybe after you checked. Stop the bots, wait 5 minutes and check again")
	}
	return nil
}

// StrategyUse is what stands in the way of moving the strategy bots to
// another account.
type StrategyUse struct {
	Busy    []string `json:"busy"`    // bots that run
	Orders  []string `json:"orders"`  // orders that may still be open
	Holding []string `json:"holding"` // coins the bots remember to have
}

// SetStrategyUse sets how the strategy service is asked.
func (h *ExchangeHandler) SetStrategyUse(ask func(ctx context.Context, checked OwnerChecked) (StrategyUse, error)) {
	h.strategyUse = ask
}

// OwnerChecked is what the owner saw at the exchange. The bots forget the orders
// and coins it settles: kept, they would be traded on the other account.
type OwnerChecked struct {
	OrdersClosed bool `json:"orders_closed"` // no order of these bots is open, and the unsure ones did not fill
	CoinsSold    bool `json:"coins_sold"`    // the coins these bots held are sold
}

// AskStrategyUse asks the strategy service at baseURL.
func AskStrategyUse(baseURL, serviceToken string) func(ctx context.Context, checked OwnerChecked) (StrategyUse, error) {
	client := &http.Client{Timeout: 10 * time.Second, Transport: &http.Transport{Proxy: nil}}
	return func(ctx context.Context, checked OwnerChecked) (use StrategyUse, err error) {
		body, err := json.Marshal(checked)
		if err != nil {
			return use, err
		}
		req, err := http.NewRequestWithContext(ctx, http.MethodPost, strings.TrimRight(baseURL, "/")+"/api/real-grid/account-change", bytes.NewReader(body))
		if err != nil {
			return use, err
		}
		req.Header.Set("Content-Type", "application/json")
		if serviceToken != "" {
			req.Header.Set("Authorization", "Bearer "+serviceToken)
		}
		resp, err := client.Do(req)
		if err != nil {
			return use, err
		}
		defer resp.Body.Close()
		if resp.StatusCode != http.StatusOK {
			return use, fmt.Errorf("HTTP %d", resp.StatusCode)
		}
		var answer struct {
			Busy    *[]string `json:"busy"`
			Orders  *[]string `json:"orders"`
			Holding *[]string `json:"holding"`
		}
		if err := json.NewDecoder(resp.Body).Decode(&answer); err != nil {
			return use, err
		}
		if answer.Busy == nil || answer.Orders == nil || answer.Holding == nil {
			return use, errors.New("no answer in it")
		}
		return StrategyUse{Busy: *answer.Busy, Orders: *answer.Orders, Holding: *answer.Holding}, nil
	}
}

// moveTimeout bounds one change of the strategy bots' account, within the server's
// time to answer.
const moveTimeout = 25 * time.Second

// StrategyAccountRequest changes the keys only the strategy bots use.
type StrategyAccountRequest struct {
	Provider   string `json:"provider"`
	APIKey     string `json:"api_key"`
	APISecret  string `json:"api_secret"`
	UseTestnet bool   `json:"use_testnet"`
	// What the owner says, for this change only.
	CoinsMoved bool `json:"coins_moved"` // the coins these bots hold are on the account they get
	OwnerChecked
}

// mayMoveStrategy refuses to change the strategy bots' account under a bot that
// runs, or that may have orders or coins there which the owner did not check: it
// would leave them behind and trade the same coins on the wrong account.
func (h *ExchangeHandler) mayMoveStrategy(ctx context.Context, req StrategyAccountRequest) error {
	if h.strategyUse == nil {
		return errors.New("the strategy service cannot be asked whether its bots stand still")
	}
	use, err := h.strategyUse(ctx, req.OwnerChecked)
	if err != nil {
		return fmt.Errorf("nothing changed: the strategy service does not say whether its bots stand still: %w", err)
	}
	if len(use.Busy) > 0 {
		return fmt.Errorf("nothing changed: stop the grid, DCA and trend bots with the kill switch first (%s)", strings.Join(use.Busy, ", "))
	}
	if len(use.Orders) > 0 {
		return fmt.Errorf("nothing changed: orders of these bots may still be open (%s). Use the kill switch again, or check at the exchange that none is open and confirm that", strings.Join(use.Orders, ", "))
	}
	if len(use.Holding) > 0 && !req.CoinsMoved {
		return fmt.Errorf("nothing changed: these bots still count on coins (%s). Sell them or move them to the other account, and confirm which", strings.Join(use.Holding, ", "))
	}
	return nil
}

// mayLeaveExchange refuses to select another exchange while the strategy bots
// have orders or coins, when they have an account of their own on this one or on
// the next: they would go on with those on another account.
func (h *ExchangeHandler) mayLeaveExchange(ctx context.Context, next config.ExchangeProvider) error {
	current := h.manager.GetCurrentProvider()
	if next == current {
		return nil
	}
	_, own, err := h.manager.StrategyAccount(ctx, current)
	if err == nil && !own {
		_, own, err = h.manager.StrategyAccount(ctx, next)
	}
	if err != nil || !own {
		return err
	}
	return h.mayMoveStrategy(ctx, StrategyAccountRequest{})
}

// StrategyAccount handles POST and DELETE /api/exchange/strategy-account. It has
// an address of its own: an older backend must not take these for the main keys.
func (h *ExchangeHandler) StrategyAccount(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost && r.Method != http.MethodDelete {
		writeJSON(w, http.StatusMethodNotAllowed, map[string]string{"error": "Method not allowed"})
		return
	}
	var req StrategyAccountRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil || req.Provider == "" {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": "Invalid request body"})
		return
	}
	if r.Method == http.MethodPost && (req.APIKey == "" || req.APISecret == "" || strings.Contains(req.APIKey+req.APISecret, "****")) {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": "The full API key and secret are required"})
		return
	}
	if req.UseTestnet {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": "The strategy bots' own account has no testnet: these keys would trade real money"})
		return
	}
	if req.CoinsMoved && req.CoinsSold { // sold ones are forgotten, moved ones must not be
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": "nothing changed: say either that the coins were moved or that they were sold, not both"})
		return
	}
	h.moving.Lock()
	defer h.moving.Unlock()
	defer h.manager.PauseStrategyOrders()()
	ctx, cancel := context.WithTimeout(r.Context(), moveTimeout)
	defer cancel()
	// Before the bots are told what the owner settled: they forget it for good.
	_, own, err := h.manager.StrategyAccount(ctx, config.ExchangeProvider(req.Provider))
	if err == nil && (req.Provider != string(config.ExchangeBinanceTH) || (r.Method == http.MethodDelete && !own)) {
		err = errors.New("nothing changed: the strategy bots have no account of their own on this exchange")
	}
	// What the bots remember is about the exchange in use: the owner's word on
	// another one must not make them forget it.
	if err == nil && h.manager.GetCurrentProvider() != config.ExchangeProvider(req.Provider) {
		err = errors.New("nothing changed: select this exchange first, then change the strategy bots' account on it")
	}
	if err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": err.Error()})
		return
	}
	ready := func(ctx context.Context) error {
		if !req.OrdersClosed { // what the bots remember is not enough here: an answer may have been lost
			return errors.New("nothing changed: check at the exchange that these bots have no open orders, and confirm that")
		}
		return h.mayMoveStrategy(ctx, req)
	}
	if r.Method == http.MethodPost {
		// It asks when the new keys are found good: the bots forget what the
		// owner settled, so not for keys that are refused.
		err = h.manager.ConfigureStrategyAccount(ctx, req.Provider, req.APIKey, req.APISecret, ready)
	} else if err = ready(ctx); err == nil {
		err = h.manager.DeleteStrategyAccount(ctx, req.Provider)
	}
	h.invalidateCache()
	if err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": err.Error()})
		return
	}
	writeJSON(w, http.StatusOK, map[string]string{"status": "success", "provider": req.Provider})
}

// cachedBalance stores a cached balance response
type cachedBalance struct {
	data      interface{}
	timestamp time.Time
}

// NewExchangeHandler creates a new exchange handler
func NewExchangeHandler(manager *exchange.ExchangeManager) *ExchangeHandler {
	return &ExchangeHandler{
		manager:      manager,
		balanceCache: make(map[string]*cachedBalance),
		cacheTTL:     5 * time.Minute,
	}
}

// getBalanceFromCache returns cached balance if available and not expired
func (h *ExchangeHandler) getBalanceFromCache(key string) (interface{}, bool) {
	h.cacheMu.RLock()
	defer h.cacheMu.RUnlock()
	if cached, ok := h.balanceCache[key]; ok && time.Since(cached.timestamp) < h.cacheTTL {
		return cached.data, true
	}
	return nil, false
}

// setBalanceCache stores balance data in cache
func (h *ExchangeHandler) setBalanceCache(key string, data interface{}) {
	h.cacheMu.Lock()
	defer h.cacheMu.Unlock()
	h.balanceCache[key] = &cachedBalance{
		data:      data,
		timestamp: time.Now(),
	}
}

// invalidateCache removes all cached data
func (h *ExchangeHandler) invalidateCache() {
	h.cacheMu.Lock()
	defer h.cacheMu.Unlock()
	h.balanceCache = make(map[string]*cachedBalance)
}

// GetExchanges returns list of supported exchanges
func (h *ExchangeHandler) GetExchanges(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		http.Error(w, "Method not allowed", http.StatusMethodNotAllowed)
		return
	}

	exchanges := h.manager.GetSupportedExchanges()
	currentProvider := h.manager.GetCurrentProvider()

	response := map[string]interface{}{
		"exchanges":        exchanges,
		"current_provider": currentProvider,
	}

	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(response)
}

// SetExchangeRequest represents request to set exchange
type SetExchangeRequest struct {
	Provider string `json:"provider"`
}

// ConfigureExchangeRequest represents request to configure exchange API keys
type ConfigureExchangeRequest struct {
	Provider   string `json:"provider"`
	APIKey     string `json:"api_key"`
	APISecret  string `json:"api_secret"`
	UseTestnet bool   `json:"use_testnet"`
	// The owner saw at the exchange that no order of the bots is open there.
	OrdersClosed bool `json:"orders_closed"`
}

// SetExchange sets the active exchange provider
func (h *ExchangeHandler) SetExchange(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusMethodNotAllowed)
		json.NewEncoder(w).Encode(map[string]string{
			"error": "Method not allowed",
		})
		return
	}

	var req SetExchangeRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusBadRequest)
		json.NewEncoder(w).Encode(map[string]string{
			"error": "Invalid request body",
		})
		return
	}

	provider := config.ExchangeProvider(req.Provider)
	h.moving.Lock()
	defer h.moving.Unlock()
	defer h.manager.PauseStrategyOrders()()
	if err := h.mayLeaveExchange(r.Context(), provider); err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": err.Error()})
		return
	}
	if err := h.manager.SelectProvider(r.Context(), provider); err != nil {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusBadRequest)
		json.NewEncoder(w).Encode(map[string]string{
			"error": err.Error(),
		})
		return
	}

	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(http.StatusOK)
	json.NewEncoder(w).Encode(map[string]string{
		"status":   "success",
		"provider": string(provider),
	})
}

// ConfigureExchange configures API keys for an exchange provider
func (h *ExchangeHandler) ConfigureExchange(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusMethodNotAllowed)
		json.NewEncoder(w).Encode(map[string]string{
			"error": "Method not allowed",
		})
		return
	}

	var req ConfigureExchangeRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusBadRequest)
		json.NewEncoder(w).Encode(map[string]string{
			"error": "Invalid request body",
		})
		return
	}

	// Validate required fields
	if req.APIKey == "" || req.APISecret == "" {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusBadRequest)
		json.NewEncoder(w).Encode(map[string]string{
			"error": "API key and secret are required",
		})
		return
	}

	// Reject masked keys (contain "****") — these are display-only values, not real credentials
	if strings.Contains(req.APIKey, "****") || strings.Contains(req.APISecret, "****") {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusBadRequest)
		json.NewEncoder(w).Encode(map[string]string{
			"error": "Cannot save masked API key. Please enter the full API key and secret.",
		})
		return
	}

	// Configure the exchange in the manager
	h.moving.Lock()
	defer h.moving.Unlock()
	ctx, cancel := context.WithTimeout(r.Context(), moveTimeout)
	defer cancel()
	err := h.manager.CheckMainKeys(ctx, req.Provider, req.APIKey, req.APISecret, req.UseTestnet)
	defer h.manager.PauseOrders()() // from here on: a stop of the bot does not wait for the check above
	if provider := config.ExchangeProvider(req.Provider); err == nil && !h.manager.SameMainKey(provider, req.APIKey, req.APISecret, req.UseTestnet) {
		err = h.mayLeaveMainKeys(ctx, provider, req.OrdersClosed)
	}
	if err == nil {
		err = h.manager.ConfigureExchange(req.Provider, req.APIKey, req.APISecret, req.UseTestnet)
	}
	h.invalidateCache()
	if err != nil {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusBadRequest)
		json.NewEncoder(w).Encode(map[string]string{
			"error": err.Error(),
		})
		return
	}

	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(http.StatusOK)
	json.NewEncoder(w).Encode(map[string]string{
		"status":   "success",
		"provider": req.Provider,
	})
}

// DeleteExchange deletes API keys for an exchange provider
func (h *ExchangeHandler) DeleteExchange(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodDelete {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusMethodNotAllowed)
		json.NewEncoder(w).Encode(map[string]string{
			"error": "Method not allowed",
		})
		return
	}

	// Read provider from request body
	var req struct {
		Provider     string `json:"provider"`
		OrdersClosed bool   `json:"orders_closed"`
	}

	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusBadRequest)
		json.NewEncoder(w).Encode(map[string]string{
			"error": "Invalid request body",
		})
		return
	}

	if req.Provider == "" {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusBadRequest)
		json.NewEncoder(w).Encode(map[string]string{
			"error": "Provider is required",
		})
		return
	}

	// Delete from the manager
	h.moving.Lock()
	defer h.moving.Unlock()
	defer h.manager.PauseOrders()()
	ctx, cancel := context.WithTimeout(r.Context(), moveTimeout)
	defer cancel()
	// Without them a restart takes the main keys of the environment, which nobody
	// compared with the strategy bots' account.
	_, own, err := h.manager.StrategyAccount(ctx, config.ExchangeProvider(req.Provider))
	if err == nil && own {
		err = errors.New("nothing deleted: the strategy bots have an account of their own here. Replace the main keys, or delete the strategy bots' keys first")
	}
	if err == nil {
		err = h.mayLeaveMainKeys(ctx, config.ExchangeProvider(req.Provider), req.OrdersClosed)
	}
	if err == nil {
		err = h.manager.DeleteExchange(req.Provider)
	}
	h.invalidateCache()
	if err != nil {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusBadRequest)
		json.NewEncoder(w).Encode(map[string]string{
			"error": err.Error(),
		})
		return
	}

	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(http.StatusOK)
	json.NewEncoder(w).Encode(map[string]string{
		"status":   "success",
		"provider": req.Provider,
	})
}

// GetConfiguredExchanges returns exchanges that have API keys configured (from DB)
func (h *ExchangeHandler) GetConfiguredExchanges(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusMethodNotAllowed)
		json.NewEncoder(w).Encode(map[string]string{"error": "Method not allowed"})
		return
	}

	keys, _ := h.manager.GetStoredAPIKeyInfos(r.Context())

	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(map[string]interface{}{
		"keys":             keys,
		"current_provider": string(h.manager.GetCurrentProvider()),
	})
}

// GetBalances returns balances for the current exchange (with caching)
func (h *ExchangeHandler) GetBalances(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		http.Error(w, "Method not allowed", http.StatusMethodNotAllowed)
		return
	}

	// Check cache first
	if cached, ok := h.getBalanceFromCache("current"); ok {
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(cached)
		return
	}

	balances, err := h.manager.GetBalances(r.Context())
	if err != nil {
		respondError(w, "Failed to fetch balances", err, http.StatusInternalServerError)
		return
	}

	response := map[string]interface{}{
		"balances": balances,
		"cached":   false,
		"exchange": string(h.manager.GetCurrentProvider()),
	}

	// Store in cache
	h.setBalanceCache("current", response)

	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(response)
}

// GetAllBalances returns aggregated balances from ALL configured exchanges
func (h *ExchangeHandler) GetAllBalances(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		http.Error(w, "Method not allowed", http.StatusMethodNotAllowed)
		return
	}

	// Check cache first
	if cached, ok := h.getBalanceFromCache("all"); ok {
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(cached)
		return
	}

	ctx := r.Context()
	provider := h.manager.GetCurrentProvider()

	// Get all configured exchanges from DB
	configuredKeys, _ := h.manager.GetStoredAPIKeyInfos(ctx)
	allBalances := make(map[string]interface{})
	var totalBalanceTHB float64
	var totalBalanceUSD float64

	for _, key := range configuredKeys {
		exchangeProvider := config.ExchangeProvider(key.Exchange)
		var balances []exchange.Balance

		// On a copy: a bot must never see another provider selected.
		source := h.manager.Snapshot()
		name := key.Exchange
		var err error
		counted := true
		if key.Account != "" {
			name += " (" + key.Account + ")"
			var own bool
			source, own, err = h.manager.StrategyAccount(ctx, exchangeProvider)
			if err == nil && !own {
				continue // deleted meanwhile
			}
			// Money that may be the main account's is shown but not added twice.
			counted = err == nil && (!h.manager.HasKeys(exchangeProvider) ||
				slices.Contains(h.manager.SeparateAccounts(ctx, exchangeProvider, source), h.manager.AccountTag(key.Exchange)))
		}
		if err == nil {
			err = source.SetCurrentProvider(exchangeProvider)
		}
		if err == nil {
			balances, err = source.GetBalances(ctx)
		}

		if err != nil {
			logger.Warn("Failed to fetch balances from exchange", "exchange", key.Exchange, "error", err)
			allBalances[name] = map[string]interface{}{
				"connected": false,
				"error":     err.Error(),
				"balances":  []exchange.Balance{},
			}
			continue
		}

		// Calculate totals for this exchange
		var exchangeTotalTHB, exchangeTotalUSD float64
		for _, b := range balances {
			// Convert to THB/USD for summary
			switch b.Currency {
			case "THB":
				exchangeTotalTHB += b.Total
			case "USDT", "USD", "BUSD":
				exchangeTotalUSD += b.Total
			}
		}

		allBalances[name] = map[string]interface{}{
			"connected":    true,
			"balances":     balances,
			"totalTHB":     exchangeTotalTHB,
			"totalUSDT":    exchangeTotalUSD,
			"balanceCount": len(balances),
		}

		if !counted {
			continue
		}
		totalBalanceTHB += exchangeTotalTHB
		totalBalanceUSD += exchangeTotalUSD
	}

	response := map[string]interface{}{
		"exchanges":       allBalances,
		"totalTHB":        totalBalanceTHB,
		"totalUSDT":       totalBalanceUSD,
		"currentProvider": string(provider),
		"exchangeCount":   len(allBalances),
		"cached":          false,
		"timestamp":       time.Now().Format(time.RFC3339),
	}

	// Store in cache
	h.setBalanceCache("all", response)

	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(response)
}

// RefreshBalances forces a refresh of all exchange balances (bypasses cache)
func (h *ExchangeHandler) RefreshBalances(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "Method not allowed", http.StatusMethodNotAllowed)
		return
	}

	// Invalidate cache
	h.invalidateCache()

	// Fetch all balances to repopulate cache
	h.GetAllBalances(w, r)
}
