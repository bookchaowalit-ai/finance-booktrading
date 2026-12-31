package exchange

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"maps"
	"strings"
	"sync"
	"time"
	"trading-bot-system/backend/internal/adapter/database"
	"trading-bot-system/backend/internal/adapter/exchange/bitkub"
	"trading-bot-system/backend/internal/config"
	"trading-bot-system/backend/internal/domain/model"
	"trading-bot-system/backend/internal/logger"
)

// keysTimeout bounds the database call that saves or removes keys.
const keysTimeout = 10 * time.Second

// ExchangeManager manages multiple exchange connections
type ExchangeManager struct {
	keysMu           sync.Mutex   // one change of keys at a time; held across the database call
	mu               sync.RWMutex // never held across a database or network call: orders wait for it
	currentProvider  config.ExchangeProvider
	binanceAdapter   *BinanceAdapter
	binanceExecutor  *BinanceOrderExecutor
	binanceTHAdapter *BinanceTHAdapter
	bitkubClient     *bitkub.Client
	apiKeys          map[string]*config.ExchangeAPIKey
	unread           map[string]*config.ExchangeAPIKey // keys of the environment, not in use while the stored ones are not read
	fromEnv          map[string]bool                   // providers whose keys the server's settings hold: they load again at each start
	dbRepo           *database.APIKeyRepository
	live             *ExchangeManager // what this is a Snapshot of, nil otherwise
	selectedOnly     bool             // see SelectedOnly
	rowPrefix        string           // before the provider in the stored keys, see strategyRow
	strategy         *strategyAccount // the strategy bots' own keys, nil in a Snapshot
	// sending is held (read) from the last check of keys and exchange until the
	// order is out; a change of either takes it before mu. After the change no
	// order goes out with what was before.
	sending sync.RWMutex
	paused  bool // the main keys are being changed; guarded by sending
	// sentAt is when an order was last sent, unsureAt when one last got no clear
	// answer, by provider.
	sentAt, unsureAt sync.Map
}

// Balance represents exchange balance
type Balance struct {
	Currency string  `json:"currency"`
	Free     float64 `json:"free"`
	Locked   float64 `json:"locked"`
	Total    float64 `json:"total"`
}

// TickerInfo represents ticker data
type TickerInfo struct {
	Symbol    string  `json:"symbol"`
	LastPrice float64 `json:"lastPrice"`
	HighPrice float64 `json:"highPrice,omitempty"`
	LowPrice  float64 `json:"lowPrice,omitempty"`
	Volume    float64 `json:"volume,omitempty"`
}

// ExchangeInfo represents exchange information
type ExchangeInfo struct {
	Provider  string    `json:"provider"`
	Name      string    `json:"name"`
	NameTH    string    `json:"name_th"`
	Connected bool      `json:"connected"`
	Testnet   bool      `json:"testnet"`
	Balances  []Balance `json:"balances,omitempty"`
}

// NewExchangeManager creates a new exchange manager
func NewExchangeManager(cfg *config.ExchangeConfig, dbRepo *database.APIKeyRepository) *ExchangeManager {
	manager := &ExchangeManager{
		currentProvider: cfg.Provider,
		apiKeys:         cfg.APIKeys,
		fromEnv:         map[string]bool{},
		dbRepo:          dbRepo,
		strategy:        newStrategyAccount(dbRepo),
	}

	for provider, key := range cfg.APIKeys {
		if key.Enabled && key.APIKey != "" {
			manager.fromEnv[provider] = true
		}
	}

	// The stored keys go before those of the environment. While they cannot be
	// read neither is used: the ones of the environment may be old, and of the
	// account the strategy bots have now.
	var dbKeys []database.ExchangeAPIKey
	if dbRepo != nil {
		var err error
		if dbKeys, err = dbRepo.GetAllAPIKeys(context.Background()); err != nil {
			logger.Error("The stored API keys cannot be read; no exchange keys are used until they can", "error", err)
			manager.unread, manager.apiKeys = cfg.APIKeys, map[string]*config.ExchangeAPIKey{}
			go manager.readKeysLater()
			return manager
		}
	}
	for provider, key := range cfg.APIKeys {
		if manager.fromEnv[provider] {
			manager.setClientLocked(provider, key)
		}
	}
	manager.takeStored(dbKeys)
	return manager
}

// keysRetry is how long to wait before the stored keys are read again.
const keysRetry = 5 * time.Second

// readKeysLater tries until the stored keys are read.
func (m *ExchangeManager) readKeysLater() {
	for {
		time.Sleep(keysRetry)
		ctx, cancel := context.WithTimeout(context.Background(), keysTimeout)
		err := m.strategyReady(ctx)
		cancel()
		if err == nil {
			logger.Info("The stored API keys are read now")
			return
		}
	}
}

// takeStored puts the stored keys in place, and those of the environment that
// waited for them.
func (m *ExchangeManager) takeStored(keys []database.ExchangeAPIKey) {
	stored := map[string]bool{}
	for _, key := range keys {
		stored[key.Provider] = true
	}
	for provider, key := range m.unread {
		if m.fromEnv[provider] && !stored[provider] {
			m.use(provider, key)
		}
	}
	m.unread = nil
	m.useStored(keys)
	if selected := m.strategy.load(keys); selected != "" {
		m.sending.Lock()
		defer m.sending.Unlock()
		m.mu.Lock()
		defer m.mu.Unlock()
		m.currentProvider = selected
	}
}

// useStored puts the stored main keys in place of those of the environment.
func (m *ExchangeManager) useStored(keys []database.ExchangeAPIKey) {
	for _, key := range keys {
		if !strings.HasPrefix(key.Provider, strategyRow) {
			m.use(key.Provider, &config.ExchangeAPIKey{APIKey: key.APIKey, APISecret: key.APISecret, UseTestnet: key.UseTestnet, Enabled: true})
		}
	}
}

// setClientLocked makes the clients of provider from key. The caller holds mu,
// or is the only one that has m yet.
func (m *ExchangeManager) setClientLocked(provider string, key *config.ExchangeAPIKey) {
	switch config.ExchangeProvider(provider) {
	case config.ExchangeBinance:
		m.binanceAdapter = NewBinanceAdapter(key.APIKey, key.APISecret, key.UseTestnet)
		m.binanceExecutor = NewBinanceOrderExecutor(key.APIKey, key.APISecret, key.UseTestnet)
	case config.ExchangeBinanceTH:
		m.binanceTHAdapter = NewBinanceTHAdapter(key.APIKey, key.APISecret)
	case config.ExchangeBitkub:
		m.bitkubClient = bitkub.NewClient(key.APIKey, key.APISecret, key.UseTestnet)
	}
}

// accountTag tells one API key and network from another without holding the key.
// The bots' client order IDs carry it.
func accountTag(apiKey string, testnet bool) string {
	sum := sha256.Sum256([]byte(fmt.Sprintf("%s|%t", apiKey, testnet)))
	return hex.EncodeToString(sum[:3])
}

// savedKey is the key, secret and network saved for provider now.
func (m *ExchangeManager) savedKey(provider config.ExchangeProvider) config.ExchangeAPIKey {
	m.mu.RLock()
	defer m.mu.RUnlock()
	if key := m.apiKeys[string(provider)]; key != nil {
		return *key
	}
	return config.ExchangeAPIKey{}
}

// Snapshot is a manager with the exchange, keys and clients of this moment. A
// bot does one round of work with one, so that a change of keys or exchange
// cannot come between the price, the balance, the lookup and the order.
func (m *ExchangeManager) Snapshot() *ExchangeManager {
	if m == nil {
		return nil
	}
	m.mu.RLock()
	defer m.mu.RUnlock()
	return &ExchangeManager{
		currentProvider:  m.currentProvider,
		binanceAdapter:   m.binanceAdapter,
		binanceExecutor:  m.binanceExecutor,
		binanceTHAdapter: m.binanceTHAdapter,
		bitkubClient:     m.bitkubClient,
		apiKeys:          maps.Clone(m.apiKeys),
		live:             m,
	}
}

// SelectedOnly makes a Snapshot sell only on the selected exchange too, as it
// buys: for a bot that does not know where the coins are.
func (m *ExchangeManager) SelectedOnly() {
	if m != nil {
		m.selectedOnly = true
	}
}

// errNoTestnetTH: the setting would promise play money and trade real money.
var errNoTestnetTH = errors.New("Binance TH has no test network, its keys always trade real money: save them without the Testnet option")

// AccountTag is the tag of the keys in use on provider, "" without keys.
func (m *ExchangeManager) AccountTag(provider string) string {
	m.mu.RLock()
	defer m.mu.RUnlock()
	return m.accountTagLocked(provider)
}

func (m *ExchangeManager) accountTagLocked(provider string) string {
	key := m.apiKeys[provider]
	if key == nil {
		return ""
	}
	return accountTag(key.APIKey, key.UseTestnet)
}

// OrderAccount is the account tag in a bot's client order ID
// (kind-run-number-tag), "" without one.
func OrderAccount(clientOrderID string) string {
	if parts := strings.Split(clientOrderID, "-"); len(parts) == 4 {
		return parts[3]
	}
	return ""
}

// ErrOtherKeys: the order belongs to the account of other keys than those in use.
var ErrOtherKeys = errors.New("the exchange keys are not the ones this order belongs to")

// otherKeysLocked reports whether clientOrderID names other keys than those in
// use on provider. Read under the lock the client is taken under, so a change
// of keys cannot come in between.
func (m *ExchangeManager) otherKeysLocked(provider config.ExchangeProvider, clientOrderID string) bool {
	account := OrderAccount(clientOrderID)
	return account != "" && account != m.accountTagLocked(string(provider))
}

// GetCurrentProvider returns the current exchange provider
func (m *ExchangeManager) GetCurrentProvider() config.ExchangeProvider {
	m.mu.RLock()
	defer m.mu.RUnlock()
	return m.currentProvider
}

// SetCurrentProvider sets the current exchange provider
func (m *ExchangeManager) SetCurrentProvider(provider config.ExchangeProvider) error {
	m.sending.Lock()
	defer m.sending.Unlock()
	m.mu.Lock()
	defer m.mu.Unlock()

	// Check if we have credentials for this provider
	if _, ok := m.apiKeys[string(provider)]; !ok {
		return fmt.Errorf("no API credentials configured for provider: %s", provider)
	}

	m.currentProvider = provider
	return nil
}

// SelectProvider is SetCurrentProvider for the user's choice. It outlives a restart
// once the strategy bots had keys of their own: on the exchange of the
// environment they would sell other coins for those they hold.
func (m *ExchangeManager) SelectProvider(ctx context.Context, provider config.ExchangeProvider) error {
	if !m.HasKeys(provider) {
		return fmt.Errorf("no API credentials configured for provider: %s", provider)
	}
	if m.strategy != nil && m.strategy.keepsSelected() {
		if err := m.strategy.storeSelected(ctx, provider); err != nil {
			return err
		}
	}
	return m.SetCurrentProvider(provider)
}

// ConfigureExchange configures API keys for an exchange provider
func (m *ExchangeManager) ConfigureExchange(provider, apiKey, apiSecret string, useTestnet bool) error {
	if useTestnet && provider == string(config.ExchangeBinanceTH) {
		return errNoTestnetTH
	}
	if strings.HasPrefix(provider, strategyRow) {
		return errStrategyRow
	}
	m.keysMu.Lock()
	defer m.keysMu.Unlock()

	// Save to database
	if m.dbRepo != nil {
		ctx, cancel := context.WithTimeout(context.Background(), keysTimeout)
		defer cancel()
		if err := m.dbRepo.SaveAPIKey(ctx, m.rowPrefix+provider, apiKey, apiSecret, useTestnet); err != nil {
			return fmt.Errorf("failed to save to database: %w", err)
		}
	}

	m.use(provider, &config.ExchangeAPIKey{
		APIKey:     apiKey,
		APISecret:  apiSecret,
		UseTestnet: useTestnet,
		Enabled:    true,
	})

	return nil
}

// DeleteExchange deletes API keys for an exchange provider. The clients that hold them
// are dropped even when the database fails; the error then says the keys are still stored.
// A running bot can then do nothing on that exchange until they are saved again.
func (m *ExchangeManager) DeleteExchange(provider string) error {
	if strings.HasPrefix(provider, strategyRow) {
		return errStrategyRow
	}
	m.keysMu.Lock()
	defer m.keysMu.Unlock()

	m.dropClients(provider)

	// A provider without stored keys is not an error for the database.
	if m.dbRepo != nil {
		ctx, cancel := context.WithTimeout(context.Background(), keysTimeout)
		defer cancel()
		if err := m.dbRepo.DeleteAPIKey(ctx, m.rowPrefix+provider); err != nil {
			logger.Error("Could not delete API key from database", "provider", provider, "error", err)
			return fmt.Errorf("the keys are out of use now, but still stored and would come back after a restart: try again")
		}
	}
	if m.fromEnv[provider] {
		return fmt.Errorf("the keys are out of use now, but the server's environment settings hold keys for %s too: remove them there, or they come back after a restart", provider)
	}
	return nil
}

func (m *ExchangeManager) dropClients(provider string) {
	m.sending.Lock()
	defer m.sending.Unlock()
	m.mu.Lock()
	defer m.mu.Unlock()

	delete(m.apiKeys, provider)
	switch config.ExchangeProvider(provider) {
	case config.ExchangeBinance:
		m.binanceAdapter = nil
		m.binanceExecutor = nil
	case config.ExchangeBinanceTH:
		m.binanceTHAdapter = nil
	case config.ExchangeBitkub:
		m.bitkubClient = nil
	}
}

// The clients below change when keys are saved or removed, so each call takes its own
// copy under the lock instead of reading the field twice.

func (m *ExchangeManager) binance() *BinanceAdapter {
	m.mu.RLock()
	defer m.mu.RUnlock()
	return m.binanceAdapter
}

func (m *ExchangeManager) executor() *BinanceOrderExecutor {
	m.mu.RLock()
	defer m.mu.RUnlock()
	return m.binanceExecutor
}

func (m *ExchangeManager) binanceTH() *BinanceTHAdapter {
	m.mu.RLock()
	defer m.mu.RUnlock()
	return m.binanceTHAdapter
}

func (m *ExchangeManager) bitkub() *bitkub.Client {
	m.mu.RLock()
	defer m.mu.RUnlock()
	return m.bitkubClient
}

// StoredAPIKeyInfo represents masked API key info for display
type StoredAPIKeyInfo struct {
	ID        string `json:"id"`
	Exchange  string `json:"exchange"`
	Account   string `json:"account,omitempty"` // "strategy" for the strategy bots' own keys
	APIKey    string `json:"apiKey"`
	APISecret string `json:"apiSecret"`
	Testnet   bool   `json:"testnet"`
	IsActive  bool   `json:"isActive"`
	CreatedAt string `json:"createdAt"`
}

// maskSecret returns first 4 chars + "****" for display
func maskSecret(s string) string {
	if len(s) <= 4 {
		return "****"
	}
	return s[:4] + "****"
}

// GetStoredAPIKeyInfos returns masked API key info from the database
func (m *ExchangeManager) GetStoredAPIKeyInfos(ctx context.Context) ([]StoredAPIKeyInfo, error) {
	if m.dbRepo == nil {
		return []StoredAPIKeyInfo{}, nil
	}
	keys, err := m.dbRepo.GetAllAPIKeys(ctx)
	if err != nil {
		return []StoredAPIKeyInfo{}, nil
	}
	result := make([]StoredAPIKeyInfo, 0, len(keys))
	for _, k := range keys {
		if strings.HasPrefix(k.Provider, proofRow) || k.Provider == selectedRow {
			continue // no keys
		}
		provider, own := strings.CutPrefix(k.Provider, strategyRow)
		account := ""
		if own {
			account = "strategy"
		}
		result = append(result, StoredAPIKeyInfo{
			ID:        k.Provider,
			Exchange:  provider,
			Account:   account,
			APIKey:    maskSecret(k.APIKey),
			APISecret: maskSecret(k.APISecret),
			Testnet:   k.UseTestnet,
			IsActive:  true,
			CreatedAt: k.CreatedAt.Format("2006-01-02T15:04:05Z"),
		})
	}
	return result, nil
}

// GetSupportedExchanges returns list of supported exchanges with their status
func (m *ExchangeManager) GetSupportedExchanges() []ExchangeInfo {
	m.mu.RLock()
	defer m.mu.RUnlock()

	// Check if Binance credentials exist
	binanceKey, hasBinance := m.apiKeys[string(config.ExchangeBinance)]
	binanceConnected := m.binanceAdapter != nil && hasBinance && binanceKey.Enabled
	binanceTestnet := false
	if hasBinance {
		binanceTestnet = binanceKey.UseTestnet
	}

	// Check if Binance TH credentials exist
	binanceTHKey, hasBinanceTH := m.apiKeys[string(config.ExchangeBinanceTH)]
	binanceTHConnected := m.binanceTHAdapter != nil && hasBinanceTH && binanceTHKey.Enabled
	binanceTHTestnet := false
	if hasBinanceTH {
		binanceTHTestnet = false // Binance TH doesn't have testnet
	}

	// Check if Bitkub credentials exist
	bitkubKey, hasBitkub := m.apiKeys[string(config.ExchangeBitkub)]
	bitkubConnected := m.bitkubClient != nil && hasBitkub && bitkubKey.Enabled
	bitkubTestnet := false
	if hasBitkub {
		bitkubTestnet = bitkubKey.UseTestnet
	}

	exchanges := []ExchangeInfo{
		{
			Provider:  string(config.ExchangeBinance),
			Name:      "Binance (Global)",
			NameTH:    "ไบแนนซ์ (ทั่วโลก)",
			Connected: binanceConnected,
			Testnet:   binanceTestnet,
		},
		{
			Provider:  string(config.ExchangeBinanceTH),
			Name:      "Binance TH (Thailand)",
			NameTH:    "ไบแนนซ์ ไทยแลนด์",
			Connected: binanceTHConnected,
			Testnet:   binanceTHTestnet,
		},
		{
			Provider:  string(config.ExchangeBitkub),
			Name:      "Bitkub",
			NameTH:    "บิทคับ",
			Connected: bitkubConnected,
			Testnet:   bitkubTestnet,
		},
	}

	return exchanges
}

// GetBalances returns balances for the current exchange
func (m *ExchangeManager) GetBalances(ctx context.Context) ([]Balance, error) {
	m.mu.RLock()
	provider := m.currentProvider
	m.mu.RUnlock()

	switch provider {
	case config.ExchangeBinance:
		return m.getBinanceBalances(ctx)
	case config.ExchangeBinanceTH:
		return m.getBinanceTHBalances(ctx)
	case config.ExchangeBitkub:
		return m.getBitkubBalances()
	default:
		return nil, fmt.Errorf("unsupported exchange: %s", provider)
	}
}

// PlaceOrder places an order on the current exchange
func (m *ExchangeManager) PlaceOrder(ctx context.Context, symbol string, side string, quantity float64, price float64) (interface{}, error) {
	return m.PlaceOrderOn(ctx, m.GetCurrentProvider(), symbol, side, quantity, price)
}

// PlaceOrderOn places an order on the given provider, so a caller can record
// the provider it trades on before submitting and never race a provider switch.
func (m *ExchangeManager) PlaceOrderOn(ctx context.Context, provider config.ExchangeProvider, symbol string, side string, quantity float64, price float64) (placed interface{}, err error) {
	defer func() { m.noteSent(provider, err) }()
	switch provider {
	case config.ExchangeBinance:
		return m.placeBinanceOrder(ctx, symbol, side, quantity, price)
	case config.ExchangeBinanceTH:
		return m.placeBinanceTHOrder(ctx, symbol, side, quantity, price)
	case config.ExchangeBitkub:
		return m.placeBitkubOrder(symbol, side, quantity, price)
	default:
		return nil, fmt.Errorf("unsupported exchange: %s", provider)
	}
}

// PlaceOrderWithClientID places an order tagged with clientOrderID and
// returns its exchange-neutral state. An error wrapping ErrOrderStateUnknown
// (see IsOrderStateUnknown) means the order may exist: look it up with
// LookupOrderByClientID before placing anything else.
func (m *ExchangeManager) PlaceOrderWithClientID(ctx context.Context, symbol, side string, quantity, price float64, clientOrderID string) (*OrderReport, error) {
	return m.PlaceOrderWithClientIDOn(ctx, m.GetCurrentProvider(), symbol, side, quantity, price, clientOrderID)
}

// PlaceOrderWithClientIDOn is PlaceOrderWithClientID on the given provider.
func (m *ExchangeManager) PlaceOrderWithClientIDOn(ctx context.Context, provider config.ExchangeProvider, symbol, side string, quantity, price float64, clientOrderID string) (report *OrderReport, err error) {
	if !ValidClientOrderID(clientOrderID) {
		return nil, fmt.Errorf("invalid client order ID %q", clientOrderID)
	}
	m.mu.RLock()
	executor := m.binanceExecutor
	thAdapter := m.binanceTHAdapter
	bk := m.bitkubClient
	otherKeys := m.otherKeysLocked(provider, clientOrderID)
	key := m.apiKeys[string(provider)]
	m.mu.RUnlock()
	if provider == config.ExchangeBinanceTH && key != nil && key.UseTestnet {
		return nil, errNoTestnetTH
	}
	if m.live != nil {
		m.live.sending.RLock()
		defer m.live.sending.RUnlock()
		if m.live.paused {
			return nil, fmt.Errorf("%w: they are being changed", ErrOtherKeys) // not sent
		}
	}
	// Keys removed or replaced since the snapshot are not used for a new order.
	if otherKeys || m.live != nil && m.live.savedKey(provider) != m.savedKey(provider) {
		return nil, ErrOtherKeys // not sent
	}
	// Nor is an exchange that is not selected any more used for a new entry.
	if (side == "BUY" || m.selectedOnly) && m.live != nil && m.live.GetCurrentProvider() != provider {
		return nil, fmt.Errorf("%s is not the selected exchange any more", provider) // not sent
	}
	NoteSent(symbol, clientOrderID, side, quantity)
	defer func() { m.noteSent(provider, err) }() // before sending is released

	switch provider {
	case config.ExchangeBinance:
		if executor == nil {
			return nil, fmt.Errorf("Binance order executor not initialized — configure API keys first")
		}
		orderType := model.OrderTypeMarket
		if price > 0 {
			orderType = model.OrderTypeLimit
		}
		placed, err := executor.PlaceOrder(ctx, &model.Order{
			ID:       clientOrderID,
			Symbol:   model.TradeSymbol(symbol),
			Side:     model.OrderSide(side),
			Type:     orderType,
			Quantity: quantity,
			Price:    price,
		})
		if err != nil {
			return nil, err
		}
		status := "NEW"
		switch placed.Status {
		case model.OrderStatusFilled:
			status = "FILLED"
		case model.OrderStatusRejected:
			status = "REJECTED"
		}
		return &OrderReport{ClientOrderID: clientOrderID, Status: status, ExecutedQty: placed.Quantity, AvgPrice: placed.Price, BaseFee: placed.BaseFee}, nil
	case config.ExchangeBinanceTH:
		if thAdapter == nil {
			return nil, fmt.Errorf("Binance TH adapter not initialized")
		}
		orderType, timeInForce := "MARKET", ""
		if price > 0 {
			orderType, timeInForce = "LIMIT", "GTC"
		}
		placed, err := thAdapter.PlaceOrderWithClientID(ctx, symbol, side, orderType, quantity, price, timeInForce, clientOrderID)
		if err != nil {
			return nil, err
		}
		report := reportFromOrder(placed)
		if side == "BUY" {
			report.BaseFee = thAdapter.buyFee(ctx, symbol, placed)
		}
		return report, nil
	case config.ExchangeBitkub:
		if bk == nil {
			return nil, fmt.Errorf("Bitkub client not initialized")
		}
		return placeBitkubWithClientID(ctx, bk, symbol, side, quantity, price, clientOrderID)
	default:
		return nil, fmt.Errorf("%w: %s", ErrReconcileUnsupported, provider)
	}
}

// LookupOrderByClientID returns the current state of an order placed with
// PlaceOrderWithClientID, or ErrOrderNotFound when the exchange never
// accepted it.
func (m *ExchangeManager) LookupOrderByClientID(ctx context.Context, symbol, clientOrderID string) (*OrderReport, error) {
	return m.LookupOrderByClientIDSince(ctx, symbol, clientOrderID, time.Time{})
}

// LookupOrderByClientIDSince is LookupOrderByClientID for an order submitted
// at or after since. Binance ignores since. Bitkub cannot query by client
// order ID, so it scans open orders and the fills made since then (see
// bitkub.FindOrderByClientID); a zero since makes absence unprovable there.
func (m *ExchangeManager) LookupOrderByClientIDSince(ctx context.Context, symbol, clientOrderID string, since time.Time) (*OrderReport, error) {
	return m.LookupOrderByClientIDOn(ctx, m.GetCurrentProvider(), symbol, clientOrderID, since)
}

// LookupOrderByClientIDOn is LookupOrderByClientIDSince on the given provider:
// an order is looked up where it was placed, whatever the current provider.
// Found with other keys than it was placed with, it proves that both are of one
// account; not found, it proves nothing and that is an error, never
// ErrOrderNotFound.
func (m *ExchangeManager) LookupOrderByClientIDOn(ctx context.Context, provider config.ExchangeProvider, symbol, clientOrderID string, since time.Time) (*OrderReport, error) {
	m.mu.RLock()
	otherKeys := m.otherKeysLocked(provider, clientOrderID)
	executor := m.binanceExecutor
	thAdapter := m.binanceTHAdapter
	bk := m.bitkubClient
	m.mu.RUnlock()

	if provider == config.ExchangeBitkub && bk != nil {
		report, err := lookupBitkubByClientID(ctx, bk, symbol, clientOrderID, since)
		if otherKeys && errors.Is(err, ErrOrderNotFound) {
			return nil, ErrOtherKeys
		}
		return report, err
	}

	var (
		order *Order
		err   error
		fee   func(ctx context.Context, symbol string, order *Order) float64
	)
	switch {
	case provider == config.ExchangeBinance && executor != nil:
		order, err = executor.GetOrderByClientID(ctx, symbol, clientOrderID)
		if errors.Is(err, ErrOrderNotFound) {
			order, err = executor.FindOrder(ctx, symbol, clientOrderID, since)
		}
		fee = executor.buyFee
	case provider == config.ExchangeBinanceTH && thAdapter != nil:
		order, err = thAdapter.GetOrderByClientID(ctx, symbol, clientOrderID)
		if errors.Is(err, ErrOrderNotFound) {
			order, err = thAdapter.FindOrder(ctx, symbol, clientOrderID, since)
		}
		fee = thAdapter.buyFee
	default:
		return nil, fmt.Errorf("%w: %s", ErrReconcileUnsupported, provider)
	}
	if err != nil && !otherKeys { // with other keys an answer would prove their account
		if final, ok := finalOrders.Load(orderIDKey(symbol, clientOrderID)); ok {
			known := final.(finalOrder).order
			order, err = &known, nil
		}
	}
	if otherKeys && errors.Is(err, ErrOrderNotFound) {
		return nil, ErrOtherKeys
	}
	if otherKeys && errors.Is(err, ErrMayBeRenamed) {
		return nil, fmt.Errorf("%w: %w", ErrOtherKeys, err) // it may be of another account
	}
	if err != nil {
		return nil, err
	}
	report := reportFromOrder(order)
	report.BaseFee = fee(ctx, symbol, order)
	return report, nil
}

// CancelOrderByClientID cancels an open order placed with
// PlaceOrderWithClientID. ErrOrderNotFound means it is not open any more;
// look it up to learn its final state. since is the submission time, used
// by Bitkub to find the order (see LookupOrderByClientIDSince).
func (m *ExchangeManager) CancelOrderByClientID(ctx context.Context, symbol, clientOrderID string, since time.Time) error {
	return m.CancelOrderByClientIDOn(ctx, m.GetCurrentProvider(), symbol, clientOrderID, since)
}

// CancelOrderByClientIDOn is CancelOrderByClientID on the given provider.
func (m *ExchangeManager) CancelOrderByClientIDOn(ctx context.Context, provider config.ExchangeProvider, symbol, clientOrderID string, since time.Time) error {
	m.mu.RLock()
	executor := m.binanceExecutor
	thAdapter := m.binanceTHAdapter
	bk := m.bitkubClient
	m.mu.RUnlock()

	switch {
	case provider == config.ExchangeBinance && executor != nil:
		return executor.CancelOrderByClientID(ctx, symbol, clientOrderID)
	case provider == config.ExchangeBinanceTH && thAdapter != nil:
		return thAdapter.CancelOrderByClientID(ctx, symbol, clientOrderID)
	case provider == config.ExchangeBitkub && bk != nil:
		if since.IsZero() {
			return fmt.Errorf("Bitkub cancel of %s needs the submission time", clientOrderID)
		}
		return cancelBitkubByClientID(ctx, bk, symbol, clientOrderID, since)
	default:
		return fmt.Errorf("%w: %s", ErrReconcileUnsupported, provider)
	}
}

// GetTicker returns ticker info for a symbol from the current exchange
func (m *ExchangeManager) GetTicker(ctx context.Context, symbol string) (*TickerInfo, error) {
	return m.GetTickerOn(ctx, m.GetCurrentProvider(), symbol)
}

// GetTickerOn returns ticker info for a symbol from the named exchange.
func (m *ExchangeManager) GetTickerOn(ctx context.Context, provider config.ExchangeProvider, symbol string) (*TickerInfo, error) {
	switch provider {
	case config.ExchangeBinance:
		return m.getBinanceTicker(ctx, symbol)
	case config.ExchangeBinanceTH:
		return m.getBinanceTHTicker(ctx, symbol)
	case config.ExchangeBitkub:
		return m.getBitkubTicker(symbol)
	default:
		return nil, fmt.Errorf("unsupported exchange: %s", provider)
	}
}

// GetBinanceTHBalances gets balances from Binance Thailand
func (m *ExchangeManager) getBinanceTHBalances(ctx context.Context) ([]Balance, error) {
	adapter := m.binanceTH()
	if adapter == nil {
		return nil, fmt.Errorf("Binance TH adapter not initialized")
	}
	return adapter.GetBalances(ctx)
}

// GetBinanceTHTicker gets ticker from Binance Thailand
func (m *ExchangeManager) getBinanceTHTicker(ctx context.Context, symbol string) (*TickerInfo, error) {
	adapter := m.binanceTH()
	if adapter == nil {
		// Binance TH's public ticker endpoint does not require credentials.
		// Keep private account/order operations disabled until API keys exist.
		return NewBinanceTHAdapter("", "").GetTicker(ctx, symbol)
	}
	return adapter.GetTicker(ctx, symbol)
}

// GetBinanceBalances gets balances from Binance
func (m *ExchangeManager) getBinanceBalances(ctx context.Context) ([]Balance, error) {
	adapter := m.binance()
	if adapter == nil {
		return nil, fmt.Errorf("Binance adapter not initialized")
	}
	return adapter.GetBalances(ctx)
}

// GetBinanceTicker gets ticker from Binance
func (m *ExchangeManager) getBinanceTicker(ctx context.Context, symbol string) (*TickerInfo, error) {
	adapter := m.binance()
	if adapter == nil {
		return nil, fmt.Errorf("Binance adapter not initialized")
	}
	return adapter.GetTicker(ctx, symbol)
}

// GetBitkubBalances gets balances from Bitkub
func (m *ExchangeManager) getBitkubBalances() ([]Balance, error) {
	client := m.bitkub()
	if client == nil {
		return nil, fmt.Errorf("Bitkub client not initialized")
	}

	// Get balances from Bitkub API
	balances, err := client.GetBalances()
	if err != nil {
		return nil, fmt.Errorf("failed to get Bitkub balances: %w", err)
	}

	result := make([]Balance, 0, len(balances))
	for _, b := range balances {
		result = append(result, Balance{
			Currency: b.Currency,
			Free:     b.Available,
			Locked:   b.Amount - b.Available,
			Total:    b.Amount,
		})
	}

	return result, nil
}

// GetBitkubTicker gets ticker from Bitkub
func (m *ExchangeManager) getBitkubTicker(symbol string) (*TickerInfo, error) {
	client := m.bitkub()
	if client == nil {
		return nil, fmt.Errorf("Bitkub client not initialized")
	}
	ticker, err := client.GetTicker(symbol)
	if err != nil {
		return nil, err
	}
	return &TickerInfo{
		Symbol:    symbol,
		LastPrice: ticker.LastPrice,
		HighPrice: ticker.High24h,
		LowPrice:  ticker.Low24h,
		Volume:    ticker.Volume24h,
	}, nil
}

// placeBinanceOrder places a REAL order on Binance Global via the order executor
func (m *ExchangeManager) placeBinanceOrder(ctx context.Context, symbol string, side string, quantity float64, price float64) (interface{}, error) {
	executor := m.executor()
	if executor == nil {
		return nil, fmt.Errorf("Binance order executor not initialized — configure API keys first")
	}

	// Determine order type
	orderType := model.OrderTypeMarket
	if price > 0 {
		orderType = model.OrderTypeLimit
	}

	order := &model.Order{
		ID:       fmt.Sprintf("real_%d", time.Now().UnixNano()),
		Symbol:   model.TradeSymbol(symbol),
		Side:     model.OrderSide(side),
		Type:     orderType,
		Quantity: quantity,
		Price:    price,
	}

	result, err := executor.PlaceOrder(ctx, order)
	if err != nil {
		return nil, fmt.Errorf("Binance order failed: %w", err)
	}

	return result, nil
}

// placeBinanceTHOrder places an order on Binance Thailand
func (m *ExchangeManager) placeBinanceTHOrder(ctx context.Context, symbol string, side string, quantity float64, price float64) (interface{}, error) {
	adapter := m.binanceTH()
	if adapter == nil {
		return nil, fmt.Errorf("Binance TH adapter not initialized")
	}

	// Determine order type
	orderType := "MARKET"
	timeInForce := ""

	if price > 0 {
		orderType = "LIMIT"
		timeInForce = "GTC" // Good Til Canceled
	}

	return adapter.PlaceOrder(ctx, symbol, side, orderType, quantity, price, timeInForce)
}

// PauseOrders refuses every order with the main keys until resume is called. It
// waits for the ones on their way, so none can land on an account that is being left.
func (m *ExchangeManager) PauseOrders() (resume func()) {
	set := func(paused bool) {
		m.sending.Lock()
		defer m.sending.Unlock()
		m.paused = paused
	}
	set(true)
	return func() { set(false) }
}

// unsureGrace is how long an order without an answer can still show up, lookGrace
// how long before a change of keys the owner may have looked at the open orders.
const (
	unsureGrace = time.Minute
	lookGrace   = 5 * time.Minute
)

func (m *ExchangeManager) noteSent(provider config.ExchangeProvider, err error) {
	if m.live != nil {
		m = m.live
	}
	m.sentAt.Store(provider, time.Now())
	if IsOrderStateUnknown(err) {
		m.unsureAt.Store(provider, time.Now())
	}
}

// NoteStart is called when the server starts: what was sent before is not known,
// so an order may have been sent a moment ago on every exchange.
func (m *ExchangeManager) NoteStart() {
	for _, provider := range []config.ExchangeProvider{config.ExchangeBinance, config.ExchangeBinanceTH, config.ExchangeBitkub} {
		m.noteSent(provider, ErrOrderStateUnknown)
	}
}

func since(times *sync.Map, provider config.ExchangeProvider, grace time.Duration) bool {
	at, ok := times.Load(provider)
	return ok && time.Since(at.(time.Time)) < grace
}

// OrderMayAppear reports whether an order sent a moment ago may have got no answer, so
// the list of open orders may not show it yet. Call it with the orders paused.
func (m *ExchangeManager) OrderMayAppear(provider config.ExchangeProvider) bool {
	return since(&m.unsureAt, provider, unsureGrace)
}

// OrderSentLately reports whether an order was sent since the owner may have
// looked at the open orders. Call it with the orders paused.
func (m *ExchangeManager) OrderSentLately(provider config.ExchangeProvider) bool {
	return since(&m.sentAt, provider, lookGrace)
}

// SameMainKey reports whether these are the main keys in use on provider, with
// their secret: a mistyped one cannot cancel anything either.
func (m *ExchangeManager) SameMainKey(provider config.ExchangeProvider, name, secret string, useTestnet bool) bool {
	return m.HasKeys(provider) && m.AccountTag(string(provider)) == accountTag(name, useTestnet) &&
		m.savedKey(provider).APISecret == secret
}

// OpenOrderCount is how many orders of symbol are open with the main keys.
func (m *ExchangeManager) OpenOrderCount(ctx context.Context, provider config.ExchangeProvider, symbol string) (int, error) {
	listed, err := m.GetOpenOrdersOn(ctx, provider, symbol)
	if err != nil {
		return 0, err
	}
	orders, ok := listed.([]Order)
	if !ok {
		return 0, fmt.Errorf("no list of orders on %s", provider)
	}
	return len(orders), nil
}

// GetOpenOrders gets all open orders for the current exchange
func (m *ExchangeManager) GetOpenOrders(ctx context.Context, symbol string) (interface{}, error) {
	return m.GetOpenOrdersOn(ctx, m.GetCurrentProvider(), symbol)
}

// GetOpenOrdersOn is GetOpenOrders on the given provider.
func (m *ExchangeManager) GetOpenOrdersOn(ctx context.Context, provider config.ExchangeProvider, symbol string) (interface{}, error) {

	switch provider {
	case config.ExchangeBinance:
		return nil, fmt.Errorf("Binance open orders not yet implemented")
	case config.ExchangeBinanceTH:
		adapter := m.binanceTH()
		if adapter == nil {
			return nil, fmt.Errorf("Binance TH adapter not initialized")
		}
		return adapter.GetOpenOrders(ctx, symbol)
	case config.ExchangeBitkub:
		return nil, fmt.Errorf("Bitkub open orders not yet implemented")
	default:
		return nil, fmt.Errorf("unsupported exchange: %s", provider)
	}
}

// CancelOrder cancels an order on the current exchange
func (m *ExchangeManager) CancelOrder(ctx context.Context, symbol string, orderID int64) error {
	return m.CancelOrderOn(ctx, m.GetCurrentProvider(), symbol, orderID)
}

// CancelOrderOn is CancelOrder on the given provider.
func (m *ExchangeManager) CancelOrderOn(ctx context.Context, provider config.ExchangeProvider, symbol string, orderID int64) error {

	switch provider {
	case config.ExchangeBinanceTH:
		adapter := m.binanceTH()
		if adapter == nil {
			return fmt.Errorf("Binance TH adapter not initialized")
		}
		return adapter.CancelOrder(ctx, symbol, orderID)
	default:
		return fmt.Errorf("cancel order not supported for exchange: %s", provider)
	}
}

// GetOrderStatus queries a single order's current status on the current exchange
func (m *ExchangeManager) GetOrderStatus(ctx context.Context, symbol string, orderID int64) (*Order, error) {
	return m.GetOrderStatusOn(ctx, m.GetCurrentProvider(), symbol, orderID)
}

// GetOrderStatusOn is GetOrderStatus on the given provider.
func (m *ExchangeManager) GetOrderStatusOn(ctx context.Context, provider config.ExchangeProvider, symbol string, orderID int64) (*Order, error) {

	switch provider {
	case config.ExchangeBinanceTH:
		adapter := m.binanceTH()
		if adapter == nil {
			return nil, fmt.Errorf("Binance TH adapter not initialized")
		}
		order, err := adapter.GetOrderStatus(ctx, symbol, orderID)
		nameOrder(adapter.baseURL, symbol, order)
		return order, err
	default:
		return nil, fmt.Errorf("order status not supported for exchange: %s", provider)
	}
}

// placeBitkubOrder places an order on Bitkub
func (m *ExchangeManager) placeBitkubOrder(symbol string, side string, quantity float64, price float64) (interface{}, error) {
	client := m.bitkub()
	if client == nil {
		return nil, fmt.Errorf("Bitkub client not initialized")
	}
	return client.PlaceOrder(symbol, side, "LIMIT", quantity, price)
}

// Connect connects to the current exchange WebSocket
func (m *ExchangeManager) Connect(ctx context.Context) error {
	m.mu.RLock()
	provider := m.currentProvider
	adapter := m.binanceAdapter
	m.mu.RUnlock()

	if provider == config.ExchangeBinance && adapter != nil {
		return adapter.Connect(ctx)
	}

	return nil
}

// Disconnect disconnects from the current exchange WebSocket
func (m *ExchangeManager) Disconnect(ctx context.Context) error {
	m.mu.RLock()
	provider := m.currentProvider
	adapter := m.binanceAdapter
	m.mu.RUnlock()

	if provider == config.ExchangeBinance && adapter != nil {
		return adapter.Disconnect(ctx)
	}

	return nil
}
