package exchange

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"maps"
	"math"
	"slices"
	"strings"
	"sync"
	"time"

	"trading-bot-system/backend/internal/adapter/database"
	"trading-bot-system/backend/internal/config"
	"trading-bot-system/backend/internal/logger"
)

// The strategy bots (grid, DCA, trend) can trade with keys of their own, so that
// their coins and the Go bot's are on different accounts of one exchange. Those
// keys are stored under strategyRow + provider. Without them the strategy bots
// use the main keys.
const strategyRow = "strategy:"

// proofRow + provider keeps, among the stored keys, which main keys were seen to
// be of another account than the strategy keys: "strategy tag:main tag,main tag".
// Tags only, no keys. It starts with strategyRow, so it is never taken for main keys.
const proofRow = strategyRow + "proof:"

// selectedRow keeps the exchange the user selected, once there are strategy keys.
const selectedRow = strategyRow + "selected"

// proofRetry is how long an account that could not be told from the main one
// is left before the balances are compared again.
const proofRetry = 10 * time.Minute

type strategyAccount struct {
	keys   *ExchangeManager
	mu     sync.Mutex
	loaded bool // the stored keys were read
	// selected tells that the selected exchange is stored. It stays so when the
	// strategy keys are deleted: the bots go on with their coins on that exchange.
	selected bool
	proven   map[accountPair]bool
	tried    map[accountPair]time.Time
	paused   bool // the account is being changed; guarded by keys.sending
}

// accountPair is the main and the strategy keys, by tag.
type accountPair struct {
	provider       config.ExchangeProvider
	main, strategy string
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
		proven: map[accountPair]bool{},
		tried:  map[accountPair]time.Time{},
	}
}

// load takes the strategy bots' keys from the stored ones, and returns the
// exchange that was selected with them ("" when there is none).
func (s *strategyAccount) load(keys []database.ExchangeAPIKey) (selected config.ExchangeProvider) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.loaded {
		return ""
	}
	for _, key := range keys {
		if key.Provider == selectedRow {
			selected = config.ExchangeProvider(key.APIKey)
		} else if provider, ok := strings.CutPrefix(key.Provider, proofRow); ok {
			strategy, mains, _ := strings.Cut(key.APIKey, ":")
			for _, main := range strings.Split(mains, ",") {
				if strategy != "" && main != "" {
					s.proven[accountPair{config.ExchangeProvider(provider), main, strategy}] = true
				}
			}
		} else if provider, ok := strings.CutPrefix(key.Provider, strategyRow); ok {
			s.keys.use(provider, &config.ExchangeAPIKey{APIKey: key.APIKey, APISecret: key.APISecret, UseTestnet: key.UseTestnet, Enabled: true})
		}
	}
	s.loaded, s.selected = true, selected != ""
	return selected
}

// keepsSelected reports whether the selected exchange is stored: from the first
// strategy keys on.
func (s *strategyAccount) keepsSelected() bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.selected
}

func (s *strategyAccount) storeSelected(ctx context.Context, provider config.ExchangeProvider) error {
	if s.keys.dbRepo == nil {
		return nil
	}
	ctx, cancel := context.WithTimeout(ctx, keysTimeout)
	defer cancel()
	if err := s.keys.dbRepo.SaveAPIKey(ctx, selectedRow, string(provider), "-", false); err != nil {
		return fmt.Errorf("nothing changed: the selected exchange cannot be stored: %w", err)
	}
	s.mu.Lock()
	s.selected = true
	s.mu.Unlock()
	return nil
}

// strategyReady reads the stored keys when that failed at the start. Until it works
// nobody knows whether the strategy bots have an account of their own, and
// they must not fall back to the main one.
//
// The main keys were not read either: all are put in place together.
func (m *ExchangeManager) strategyReady(ctx context.Context) error {
	s := m.strategy
	s.mu.Lock()
	loaded := s.loaded
	s.mu.Unlock()
	if loaded {
		return nil
	}
	if !m.keysMu.TryLock() { // nor may a slow read hold up the other account's requests
		return errors.New("the strategy bots' keys are being read, try again")
	}
	defer m.keysMu.Unlock()
	keys, err := s.keys.dbRepo.GetAllAPIKeys(ctx)
	if err != nil {
		return fmt.Errorf("the strategy bots' keys cannot be read: %w", err)
	}
	m.takeStored(keys)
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
		selected := m.GetCurrentProvider()
		if err := m.strategyReady(ctx); err != nil {
			return nil, false, err
		}
		if m.GetCurrentProvider() != selected {
			// This read brought the selected exchange back: the caller has the old one.
			return nil, false, errors.New("the selected exchange changed just now, try again")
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
	errAccountsUnsure = errors.New("nothing changed: it cannot be shown that this is another account than the main bot's. Both keys must be able to read their balance, and at least one account must hold something")
)

// PauseStrategyOrders refuses the strategy bots' orders until resume is called.
// It waits for the ones on their way, so none can land on an account that is
// being left, not even from a bot that restarts meanwhile.
func (m *ExchangeManager) PauseStrategyOrders() (resume func()) {
	if m.strategy == nil {
		return func() {}
	}
	set := func(paused bool) {
		m.strategy.keys.sending.Lock()
		defer m.strategy.keys.sending.Unlock()
		m.strategy.paused = paused
	}
	set(true)
	return func() { set(false) }
}

// PlaceForStrategy sends an order of a strategy bot on the account named by tag,
// or not at all: no change of keys can come between the check and the order.
func (m *ExchangeManager) PlaceForStrategy(ctx context.Context, provider config.ExchangeProvider, tag, symbol, side string, quantity, price float64) (any, error) {
	if m.strategy != nil {
		if err := m.strategyReady(ctx); err != nil { // it may change keys: before the locks
			return nil, err
		}
		if side == "BUY" { // asks the exchange, so before the locks
			if account, own, err := m.StrategyAccount(ctx, provider); err == nil && own {
				m.SeparateAccounts(ctx, provider, account)
			}
		}
	}
	m.sending.RLock()
	defer m.sending.RUnlock()
	if m.paused {
		return nil, fmt.Errorf("%w: they are being changed", ErrOtherKeys) // not sent
	}
	if m.strategy != nil {
		m.strategy.keys.sending.RLock()
		defer m.strategy.keys.sending.RUnlock()
		if m.strategy.paused {
			return nil, fmt.Errorf("%w: the account is being changed", ErrOtherKeys) // not sent
		}
	}
	account, own, err := m.StrategyAccount(ctx, provider)
	if err != nil {
		return nil, err
	}
	if own && account.AccountTag(string(provider)) == m.AccountTag(string(provider)) {
		// Keys from the environment are not compared before they are used.
		return nil, fmt.Errorf("not sent, the main bot now has the strategy bots' keys: %w", errSameAccount)
	}
	if account.AccountTag(string(provider)) != tag {
		return nil, ErrOtherKeys // not sent
	}
	// Two keys of one account would add up to more than either bot may hold. A sell
	// takes only what the main bot does not count as its own, so it may go.
	if own && side == "BUY" && m.HasKeys(provider) && !m.strategy.isProven(accountPair{provider, m.AccountTag(string(provider)), tag}) {
		return nil, fmt.Errorf("not sent, the strategy bots buy nothing until it is shown that the main keys are of another account: %w", errAccountsUnsure)
	}
	return account.PlaceOrderOn(ctx, provider, symbol, side, quantity, price)
}

// SeparateAccounts names the main keys, of now and before, that are known to be of
// another account than the strategy keys. The accounts were compared before the
// keys were saved; after a restart or a change of the main keys the balances
// are compared again, and until they prove it the strategy bots go on leaving
// the Go bot's coins alone.
func (m *ExchangeManager) SeparateAccounts(ctx context.Context, provider config.ExchangeProvider, strategy *ExchangeManager) (mainKeys []string) {
	mainKeys = []string{}
	s := m.strategy
	if s == nil {
		return mainKeys
	}
	main := m.on(provider)
	pair := accountPair{provider, main.AccountTag(string(provider)), strategy.AccountTag(string(provider))}
	s.mu.Lock()
	compare := main.HasKeys(provider) && !s.proven[pair] && time.Since(s.tried[pair]) >= proofRetry
	if compare {
		s.tried[pair] = time.Now()
	}
	s.mu.Unlock()
	if compare && separate(ctx, main, strategy) == nil {
		s.prove(pair)
	}
	return append(mainKeys, s.provenFor(provider, pair.strategy)...)
}

func (s *strategyAccount) isProven(pair accountPair) bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.proven[pair]
}

// provenFor lists the main keys, by tag, proven to be of another account than strategy.
func (s *strategyAccount) provenFor(provider config.ExchangeProvider, strategy string) (mainKeys []string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	for p := range s.proven {
		if p.provider == provider && p.strategy == strategy {
			mainKeys = append(mainKeys, p.main)
		}
	}
	slices.Sort(mainKeys)
	return mainKeys
}

// separate is nil when a and b, both on Binance TH, are different accounts. The
// balances and the BTC deposit addresses both have to show it: a late answer can
// make the balances of one account differ.
func separate(ctx context.Context, a, b *ExchangeManager) error {
	if err := differentAccounts(ctx, a.GetBalances, b.GetBalances); err != nil {
		return err
	}
	one, two := a.binanceTH(), b.binanceTH()
	if one == nil || two == nil {
		return nil
	}
	first, err := one.DepositAddress(ctx, "BTC")
	if err != nil {
		return fmt.Errorf("%w. The BTC deposit address cannot be read: %w", errAccountsUnsure, err)
	}
	second, err := two.DepositAddress(ctx, "BTC")
	if err != nil {
		return fmt.Errorf("%w. The BTC deposit address cannot be read: %w", errAccountsUnsure, err)
	}
	if first == "" && second == "" {
		return fmt.Errorf("%w. Neither account has a BTC deposit address: open the BTC deposit page of one at the exchange", errAccountsUnsure)
	}
	if first == second {
		return errSameAccount
	}
	return nil
}

// accountRefs keeps, by key tag, which account a key is of.
var (
	accountRefsMu sync.Mutex
	accountRefs   = map[string]accountRef{}
)

type accountRef struct {
	ref   string
	tried time.Time
}

const (
	accountRefRetry   = time.Minute
	accountRefTimeout = 2 * time.Second
)

// AccountRef tells which account the keys in use on provider are of: a hash of its
// BTC deposit address, the same for every key of one account. "" when it is
// not known, which says nothing. Only Binance TH.
func (m *ExchangeManager) AccountRef(ctx context.Context, provider config.ExchangeProvider) string {
	m.mu.RLock()
	client, tag := m.binanceTHAdapter, m.accountTagLocked(string(provider))
	m.mu.RUnlock()
	if provider != config.ExchangeBinanceTH || client == nil || tag == "" {
		return ""
	}
	accountRefsMu.Lock()
	known := accountRefs[tag]
	ask := known.ref == "" && time.Since(known.tried) >= accountRefRetry
	if ask {
		accountRefs[tag] = accountRef{tried: time.Now()}
	}
	accountRefsMu.Unlock()
	if !ask {
		return known.ref
	}
	ctx, cancel := context.WithTimeout(ctx, accountRefTimeout)
	defer cancel()
	address, err := client.DepositAddress(ctx, "BTC")
	if err != nil || address == "" {
		logger.Warn("The account of the keys is not known", "error", err)
		return ""
	}
	sum := sha256.Sum256([]byte("account|" + address))
	known.ref = hex.EncodeToString(sum[:8])
	accountRefsMu.Lock()
	defer accountRefsMu.Unlock()
	accountRefs[tag] = accountRef{ref: known.ref}
	return known.ref
}

// sameAmounts compares totals; adding free and locked up can differ in the last digit.
func sameAmounts(a, b float64) bool {
	return math.Abs(a-b) <= 1e-9*math.Max(1e-3, math.Max(math.Abs(a), math.Abs(b)))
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
		case !maps.EqualFunc(first, again, sameAmounts):
			return errAccountsUnsure
		case maps.EqualFunc(first, other, sameAmounts) && len(first) > 0:
			return errSameAccount
		case maps.EqualFunc(first, other, sameAmounts):
			return errAccountsUnsure // both empty
		}
	}
	return nil
}

// trialAccount uses keys that are not saved.
func trialAccount(provider config.ExchangeProvider, apiKey, apiSecret string, useTestnet bool) *ExchangeManager {
	trial := &ExchangeManager{currentProvider: provider, apiKeys: map[string]*config.ExchangeAPIKey{}}
	trial.use(string(provider), &config.ExchangeAPIKey{APIKey: apiKey, APISecret: apiSecret, UseTestnet: useTestnet, Enabled: true})
	return trial
}

// ConfigureStrategyAccount saves keys of their own for the strategy bots, once the
// balances prove that they are of another account. ready is asked last, right
// before the save. Only Binance TH: on the others the kill switch can neither
// list nor cancel orders.
func (m *ExchangeManager) ConfigureStrategyAccount(ctx context.Context, provider, apiKey, apiSecret string, ready func(context.Context) error) error {
	name := config.ExchangeProvider(provider)
	if name != config.ExchangeBinanceTH {
		return errors.New("a separate account for the strategy bots works on Binance TH only: the kill switch cannot cancel orders on the other exchanges")
	}
	if m.strategy == nil {
		return errors.New("no separate account here")
	}
	if err := m.strategyReady(ctx); err != nil {
		return err
	}
	main := m.on(name)
	if !main.HasKeys(name) {
		return errors.New("save the main bot's keys for this exchange first")
	}
	if main.savedKey(name).APIKey == apiKey {
		return errSameAccount
	}
	if err := separate(ctx, main, trialAccount(name, apiKey, apiSecret, false)); err != nil {
		return err
	}
	if err := ready(ctx); err != nil {
		return err
	}
	if err := m.strategy.storeSelected(ctx, m.GetCurrentProvider()); err != nil {
		return err
	}
	if err := m.strategy.keys.ConfigureExchange(provider, apiKey, apiSecret, false); err != nil {
		return err
	}
	m.strategy.prove(accountPair{name, main.AccountTag(provider), accountTag(apiKey, false)})
	return nil
}

// prove keeps that the two keys were seen to be of different accounts.
func (s *strategyAccount) prove(pair accountPair) {
	s.mu.Lock()
	s.proven[pair] = true
	s.mu.Unlock()
	if s.keys.dbRepo == nil {
		return
	}
	// A restart must not lose it: equal balances could not prove it again.
	ctx, cancel := context.WithTimeout(context.Background(), keysTimeout)
	defer cancel()
	row := pair.strategy + ":" + strings.Join(s.provenFor(pair.provider, pair.strategy), ",")
	if err := s.keys.dbRepo.SaveAPIKey(ctx, proofRow+string(pair.provider), row, "-", false); err != nil {
		logger.Warn("The proof of two accounts is not stored; after a restart the balances are compared again", "error", err)
	}
}

// CheckMainKeys refuses main keys that are not shown to be of another account
// than the one the strategy bots have for themselves.
func (m *ExchangeManager) CheckMainKeys(ctx context.Context, provider, apiKey, apiSecret string, useTestnet bool) error {
	name := config.ExchangeProvider(provider)
	strategy, own, err := m.StrategyAccount(ctx, name)
	if err != nil || !own {
		return err
	}
	err = errSameAccount
	if strategy.savedKey(name).APIKey != apiKey {
		err = separate(ctx, strategy, trialAccount(name, apiKey, apiSecret, useTestnet))
	}
	if err != nil {
		return fmt.Errorf("the strategy bots have an account of their own; use other keys here, or delete theirs first: %w", err)
	}
	m.strategy.prove(accountPair{name, accountTag(apiKey, useTestnet), strategy.AccountTag(provider)})
	return nil
}

// DeleteStrategyAccount removes the strategy bots' own keys: they trade with the
// main keys again.
func (m *ExchangeManager) DeleteStrategyAccount(ctx context.Context, provider string) error {
	if m.strategy == nil {
		return nil
	}
	if err := m.strategyReady(ctx); err != nil {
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

// UseStrategyKeysForTest puts made-up strategy keys in place without asking the exchange.
func (m *ExchangeManager) UseStrategyKeysForTest(provider, apiKey string) {
	m.strategy.keys.use(provider, &config.ExchangeAPIKey{APIKey: apiKey, APISecret: "dummy", Enabled: true})
}
