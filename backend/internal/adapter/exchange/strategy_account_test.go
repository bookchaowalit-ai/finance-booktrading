package exchange

import (
	"context"
	"errors"
	"net/http"
	"testing"

	"trading-bot-system/backend/internal/adapter/database"
	"trading-bot-system/backend/internal/config"
)

const th = config.ExchangeBinanceTH

func managerWith(key string) *ExchangeManager {
	keys := map[string]*config.ExchangeAPIKey{}
	if key != "" {
		keys[string(th)] = &config.ExchangeAPIKey{APIKey: key, APISecret: "dummy", Enabled: true}
	}
	return NewExchangeManager(&config.ExchangeConfig{Provider: th, APIKeys: keys}, nil)
}

func TestStrategyBotsUseTheMainKeysUntilTheyHaveTheirOwn(t *testing.T) {
	m := managerWith("main-key")
	account, own, err := m.StrategyAccount(context.Background(), th)
	if err != nil || own || account.AccountTag(string(th)) != m.AccountTag(string(th)) {
		t.Fatalf("got own=%v err=%v", own, err)
	}

	m.strategy.keys.use(string(th), &config.ExchangeAPIKey{APIKey: "strategy-key", APISecret: "dummy", Enabled: true})
	mainTag := m.AccountTag(string(th))
	account, own, err = m.StrategyAccount(context.Background(), th)
	if err != nil || !own || account.AccountTag(string(th)) == mainTag {
		t.Fatalf("their own keys are not used: own=%v err=%v", own, err)
	}
	if account.binanceTH() == nil || account.binanceTH() == m.binanceTH() {
		t.Fatal("the client is the main one")
	}
	// Another exchange without keys of their own: the main keys, as before.
	if _, own, _ := m.StrategyAccount(context.Background(), config.ExchangeBitkub); own {
		t.Fatal("keys of one exchange used for another")
	}

	if err := m.DeleteStrategyAccount(context.Background(), string(th)); err != nil {
		t.Fatal(err)
	}
	if _, own, _ := m.StrategyAccount(context.Background(), th); own || m.binanceTH() == nil {
		t.Fatal("after the delete the main keys are used again, and stay")
	}
}

// Stored keys of the strategy bots never become the main keys.
func TestStoredStrategyKeysAreLoadedApart(t *testing.T) {
	s := newStrategyAccount(nil)
	s.loaded = false
	s.load([]database.ExchangeAPIKey{
		{Provider: string(th), APIKey: "main-key"},
		{Provider: strategyRow + string(th), APIKey: "strategy-key"},
	})
	if got := s.keys.savedKey(th).APIKey; got != "strategy-key" {
		t.Fatalf("got %q", got)
	}
}

func TestMainKeyIsNotTakenForTheStrategyBots(t *testing.T) {
	m := managerWith("main-key")
	if _, err := m.ConfigureStrategyAccount(context.Background(), string(th), "main-key", "dummy", false); !errors.Is(err, errSameAccount) {
		t.Fatalf("got %v", err)
	}
	if _, err := m.ConfigureStrategyAccount(context.Background(), string(th), "other-key", "dummy", true); !errors.Is(err, errNoTestnetTH) {
		t.Fatalf("got %v", err)
	}
	if _, own, _ := m.StrategyAccount(context.Background(), th); own {
		t.Fatal("refused keys are in use")
	}
}

func TestAccountsAreToldApartByTheirBalances(t *testing.T) {
	reads := func(all ...[]Balance) func(context.Context) ([]Balance, error) {
		return func(context.Context) ([]Balance, error) {
			b := all[0]
			if len(all) > 1 {
				all = all[1:]
			}
			if b == nil {
				return nil, errors.New("down")
			}
			return b, nil
		}
	}
	one := []Balance{{Currency: "THB", Free: 100}}
	oneLocked := []Balance{{Currency: "THB", Free: 40, Locked: 60}, {Currency: "BTC"}}
	two := []Balance{{Currency: "THB", Free: 70}}
	empty := []Balance{}
	for name, c := range map[string]struct {
		main, strategy func(context.Context) ([]Balance, error)
		want           error
	}{
		"two accounts":                 {reads(one), reads(two), nil},
		"strategy account still empty": {reads(one), reads(empty), nil},
		"two keys of one account":      {reads(one), reads(oneLocked), errSameAccount},
		"both empty":                   {reads(empty), reads(empty), errAccountsUnsure},
		"a trade in between":           {reads(one, two), reads(two), errAccountsUnsure},
		"one answer was old":           {reads(one), reads(two, one), errSameAccount},
		"strategy keys do not work":    {reads(one), reads(nil), errAccountsUnsure},
		"main keys do not work":        {reads(nil), reads(one), errAccountsUnsure},
	} {
		if err := differentAccounts(context.Background(), c.main, c.strategy); !errors.Is(err, c.want) {
			t.Errorf("%s: got %v, want %v", name, err, c.want)
		}
	}
}

// Proven once per pair of keys: new keys are compared again.
func TestSeparateAccountsIsAboutTheseKeys(t *testing.T) {
	m := managerWith("main-key")
	m.strategy.keys.use(string(th), &config.ExchangeAPIKey{APIKey: "strategy-key", APISecret: "dummy", Enabled: true})
	calls := 0
	serve := func(manager *ExchangeManager, balance string) {
		manager.binanceTHAdapter = newTestTHAdapter(t, func(w http.ResponseWriter, r *http.Request) {
			calls++
			_, _ = w.Write([]byte(`{"balances":[{"asset":"THB","free":"` + balance + `","locked":"0"}]}`))
		})
	}
	serve(m, "100")
	serve(m.strategy.keys, "50")
	account, _, _ := m.StrategyAccount(context.Background(), th)
	if !m.SeparateAccounts(context.Background(), th, account) {
		t.Fatal("two accounts not told apart")
	}
	before := calls
	if !m.SeparateAccounts(context.Background(), th, account) || calls != before {
		t.Fatal("compared again although proven")
	}

	m.strategy.keys.use(string(th), &config.ExchangeAPIKey{APIKey: "second-key-of-main", APISecret: "dummy", Enabled: true})
	serve(m.strategy.keys, "100")
	account, _, _ = m.StrategyAccount(context.Background(), th)
	if m.SeparateAccounts(context.Background(), th, account) {
		t.Fatal("two keys of one account taken for two accounts")
	}
}

func TestStrategyOrderIsSentOnlyWithTheKeysItWasSizedFor(t *testing.T) {
	m := managerWith("main-key")
	sent := 0
	m.binanceTHAdapter = newTestTHAdapter(t, func(w http.ResponseWriter, r *http.Request) { sent++ })
	tag := m.AccountTag(string(th))
	m.strategy.keys.use(string(th), &config.ExchangeAPIKey{APIKey: "strategy-key", APISecret: "dummy", Enabled: true})
	if _, err := m.PlaceForStrategy(context.Background(), th, tag, "BTCTHB", "SELL", 1, 100); !errors.Is(err, ErrOtherKeys) || sent != 0 {
		t.Fatalf("sent=%d err=%v", sent, err)
	}
}

func TestMainKeysCannotTouchTheStoredStrategyKeys(t *testing.T) {
	m := managerWith("main-key")
	if err := m.ConfigureExchange("strategy:binance_th", "some-key", "dummy", false); !errors.Is(err, errStrategyRow) {
		t.Fatalf("save: %v", err)
	}
	if err := m.DeleteExchange("strategy:binance_th"); !errors.Is(err, errStrategyRow) {
		t.Fatalf("delete: %v", err)
	}
	if _, err := managerWith("").ConfigureStrategyAccount(context.Background(), string(th), "some-key", "dummy", false); err == nil {
		t.Fatal("saved without main keys: the exchange could not be selected")
	}
}
