package exchange

import (
	"context"
	"errors"
	"fmt"
	"maps"
	"strings"
	"sync"
	"time"

	"trading-bot-system/backend/internal/adapter/database"
	"trading-bot-system/backend/internal/config"
)

// The strategy bots (grid, DCA, trend) can trade with keys of their own, so that
// their coins and the Go bot's are on different accounts of one exchange. Those
// keys are stored under strategyRow + provider. Without them the strategy bots
// use the main keys.
const strategyRow = "strategy:"

// proofRetry is how long an account that could not be told from the main one
// is left before the balances are compared again.
const proofRetry = 10 * time.Minute

type strategyAccount struct {
	keys   *ExchangeManager
	mu     sync.Mutex
	loaded bool // the stored keys were read
	proven map[string]bool
	tried  map[string]time.Time
}

func newStrategyAccount(dbRepo *database.APIKeyRepository) *strategyAccount {
	return &strategyAccount{
		keys: &ExchangeManager{
			apiKeys:   map[string]*config.ExchangeAPIKey{},
			fromEnv:   map[string]bool{},
			dbRepo:    dbRepo,
			rowPrefix: strategyRow,
		},
		loaded: dbRepo == nil,
		proven: map[string]bool{},
		tried:  map[string]time.Time{},
	}
}

// load takes the strategy bots' keys from the stored ones.
func (s *strategyAccount) load(keys []database.ExchangeAPIKey) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.loaded {
		return
	}
	for _, key := range keys {
		if provider, ok := strings.CutPrefix(key.Provider, strategyRow); ok {
			s.keys.use(provider, &config.ExchangeAPIKey{APIKey: key.APIKey, APISecret: key.APISecret, UseTestnet: key.UseTestnet, Enabled: true})
		}
	}
	s.loaded = true
}

// ready reads the stored keys when that failed at the start. Until it works
// nobody knows whether the strategy bots have an account of their own, and
// they must not fall back to the main one.
func (s *strategyAccount) ready(ctx context.Context) error {
	s.mu.Lock()
	loaded := s.loaded
	s.mu.Unlock()
	if loaded {
		return nil
	}
	keys, err := s.keys.dbRepo.GetAllAPIKeys(ctx)
	if err != nil {
		return fmt.Errorf("the strategy bots' keys cannot be read: %w", err)
	}
	s.load(keys)
	return nil
}

// use puts key and its clients in place for provider.
func (m *ExchangeManager) use(provider string, key *config.ExchangeAPIKey) {
	m.sending.Lock()
	defer m.sending.Unlock()
	m.mu.Lock()
	defer m.mu.Unlock()
	m.apiKeys[provider] = key
	m.setClientLocked(provider, key)
}

// on is a Snapshot with provider selected.
func (m *ExchangeManager) on(provider config.ExchangeProvider) *ExchangeManager {
	snap := m.Snapshot()
	snap.currentProvider = provider
	return snap
}

// StrategyAccount is the account the strategy bots trade on at provider, with
// the keys of this moment; own tells that it has keys of its own.
func (m *ExchangeManager) StrategyAccount(ctx context.Context, provider config.ExchangeProvider) (account *ExchangeManager, own bool, err error) {
	if m.strategy != nil {
		if err := m.strategy.ready(ctx); err != nil {
			return nil, false, err
		}
		if snap := m.strategy.keys.on(provider); snap.HasKeys(provider) {
			return snap, true, nil
		}
	}
	return m.on(provider), false, nil
}

// HasKeys reports whether provider has keys here.
func (m *ExchangeManager) HasKeys(provider config.ExchangeProvider) bool {
	return m.savedKey(provider).APIKey != ""
}

var (
	errSameAccount    = errors.New("these keys belong to the account the main bot trades on: make a separate account (sub-account) for the strategy bots and use its keys. If they are of two accounts that hold exactly the same amounts, change one amount a little and try again")
	errStrategyRow    = errors.New("these are the strategy bots' keys: name them with account \"strategy\"")
	errAccountsUnsure = errors.New("the two accounts cannot be told apart yet")
)

// PlaceForStrategy sends an order of a strategy bot on the account named by tag,
// or not at all: no change of keys can come between the check and the order.
func (m *ExchangeManager) PlaceForStrategy(ctx context.Context, provider config.ExchangeProvider, tag, symbol, side string, quantity, price float64) (any, error) {
	m.sending.RLock()
	defer m.sending.RUnlock()
	if m.strategy != nil {
		m.strategy.keys.sending.RLock()
		defer m.strategy.keys.sending.RUnlock()
	}
	account, _, err := m.StrategyAccount(ctx, provider)
	if err != nil {
		return nil, err
	}
	if account.AccountTag(string(provider)) != tag {
		return nil, ErrOtherKeys // not sent
	}
	return account.PlaceOrderOn(ctx, provider, symbol, side, quantity, price)
}

// SeparateAccounts reports whether the strategy keys are known to be of another
// account than the main keys. Two keys can be of one account, so the balances
// are compared; until they prove it, the strategy bots go on leaving the Go
// bot's coins alone.
func (m *ExchangeManager) SeparateAccounts(ctx context.Context, provider config.ExchangeProvider, strategy *ExchangeManager) bool {
	s := m.strategy
	if s == nil {
		return false
	}
	main := m.on(provider)
	if !main.HasKeys(provider) {
		return false
	}
	pair := string(provider) + "|" + main.AccountTag(string(provider)) + "|" + strategy.AccountTag(string(provider))
	s.mu.Lock()
	if s.proven[pair] || time.Since(s.tried[pair]) < proofRetry {
		defer s.mu.Unlock()
		return s.proven[pair]
	}
	s.tried[pair] = time.Now()
	s.mu.Unlock()
	if differentAccounts(ctx, main.GetBalances, strategy.GetBalances) != nil {
		return false
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	s.proven[pair] = true
	return true
}

// differentAccounts is nil when the two balances are of different accounts:
// they differ twice while the main one stood still, so no trade in between
// explains it.
func differentAccounts(ctx context.Context, main, strategy func(context.Context) ([]Balance, error)) error {
	read := func(from func(context.Context) ([]Balance, error)) (map[string]float64, error) {
		balances, err := from(ctx)
		if err != nil {
			return nil, err
		}
		totals := map[string]float64{}
		for _, b := range balances {
			if total := b.Free + b.Locked; total != 0 {
				totals[b.Currency] = total
			}
		}
		return totals, nil
	}
	first, err := read(main)
	if err != nil {
		return fmt.Errorf("%w: %w", errAccountsUnsure, err)
	}
	for range 2 {
		other, err := read(strategy)
		if err != nil {
			return fmt.Errorf("%w: %w", errAccountsUnsure, err)
		}
		again, err := read(main)
		if err != nil {
			return fmt.Errorf("%w: %w", errAccountsUnsure, err)
		}
		switch {
		case !maps.Equal(first, again):
			return errAccountsUnsure
		case maps.Equal(first, other) && len(first) > 0:
			return errSameAccount
		case maps.Equal(first, other):
			return errAccountsUnsure // both empty
		}
	}
	return nil
}

// ConfigureStrategyAccount saves keys of their own for the strategy bots. The
// warning tells what the owner should know although the keys were saved.
func (m *ExchangeManager) ConfigureStrategyAccount(ctx context.Context, provider, apiKey, apiSecret string, useTestnet bool) (warning string, err error) {
	name := config.ExchangeProvider(provider)
	switch name {
	case config.ExchangeBinance, config.ExchangeBinanceTH, config.ExchangeBitkub:
	default:
		return "", fmt.Errorf("unknown exchange %q", provider)
	}
	if useTestnet && name == config.ExchangeBinanceTH {
		return "", errNoTestnetTH
	}
	if m.strategy == nil {
		return "", errors.New("no separate account here")
	}
	if err := m.strategy.ready(ctx); err != nil {
		return "", err
	}
	main := m.on(name)
	if !main.HasKeys(name) {
		return "", errors.New("save the main bot's keys for this exchange first")
	}
	if main.savedKey(name).APIKey == apiKey {
		return "", errSameAccount
	}
	trial := &ExchangeManager{currentProvider: name, apiKeys: map[string]*config.ExchangeAPIKey{}}
	trial.use(provider, &config.ExchangeAPIKey{APIKey: apiKey, APISecret: apiSecret, UseTestnet: useTestnet, Enabled: true})
	switch err := differentAccounts(ctx, main.GetBalances, trial.GetBalances); {
	case errors.Is(err, errSameAccount):
		return "", err
	case err != nil:
		warning = "Saved, but it is not proven yet that this is another account than the main bot's. Until then the strategy bots leave the main bot's coins alone, as before."
	}
	return warning, m.strategy.keys.ConfigureExchange(provider, apiKey, apiSecret, useTestnet)
}

// DeleteStrategyAccount removes the strategy bots' own keys: they trade with the
// main keys again.
func (m *ExchangeManager) DeleteStrategyAccount(ctx context.Context, provider string) error {
	if m.strategy == nil {
		return nil
	}
	if err := m.strategy.ready(ctx); err != nil {
		return err
	}
	keys := m.strategy.keys
	keys.keysMu.Lock()
	defer keys.keysMu.Unlock()
	// Stored keys first: while they stay stored they stay in use, or the bots
	// would trade on the main account until the next restart.
	if keys.dbRepo != nil {
		ctx, cancel := context.WithTimeout(ctx, keysTimeout)
		defer cancel()
		if err := keys.dbRepo.DeleteAPIKey(ctx, strategyRow+provider); err != nil {
			return fmt.Errorf("the keys could not be deleted and are still in use, try again: %w", err)
		}
	}
	keys.dropClients(provider)
	return nil
}
