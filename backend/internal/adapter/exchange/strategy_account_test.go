package exchange

import (
	"context"
	"errors"
	"github.com/jackc/pgx/v5/pgxpool"
	"net/http"
	"slices"
	"testing"
	"time"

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

// Equal balances after a restart cannot prove it again.
func TestTheProofOfTwoAccountsOutlivesARestart(t *testing.T) {
	m := managerWith("main-key")
	m.strategy.loaded = false
	m.strategy.load([]database.ExchangeAPIKey{
		{Provider: strategyRow + string(th), APIKey: "strategy-key"},
		{Provider: proofRow + string(th), APIKey: accountTag("strategy-key", false) + ":" + accountTag("main-key", false) + ",older1"},
	})
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	account, own, err := m.StrategyAccount(ctx, th)
	if err != nil || !own {
		t.Fatalf("own=%v err=%v", own, err)
	}
	if got := m.SeparateAccounts(ctx, th, account); len(got) != 2 || !slices.Contains(got, accountTag("main-key", false)) {
		t.Fatalf("got %v", got)
	}
	// Other strategy keys: nothing is proven for them.
	m.strategy.keys.use(string(th), &config.ExchangeAPIKey{APIKey: "next-key", APISecret: "dummy", Enabled: true})
	account, _, _ = m.StrategyAccount(ctx, th)
	if got := m.SeparateAccounts(ctx, th, account); len(got) != 0 {
		t.Fatalf("proof of other keys used: %v", got)
	}
}

func TestOneDepositAddressIsOneAccount(t *testing.T) {
	on := func(thb, address string) *ExchangeManager {
		return &ExchangeManager{currentProvider: th, binanceTHAdapter: newTestTHAdapter(t, func(w http.ResponseWriter, r *http.Request) {
			switch {
			case r.URL.Path == "/api/v1/accountV2":
				_, _ = w.Write([]byte(`{"balances":[{"asset":"THB","free":"` + thb + `","locked":"0"}]}`))
			case address == "?":
				w.WriteHeader(http.StatusBadRequest)
			default:
				_, _ = w.Write([]byte(`{"address":"` + address + `","coin":"BTC"}`))
			}
		})}
	}
	for name, c := range map[string]struct {
		one, two *ExchangeManager
		want     error
	}{
		"late balances of one account": {on("100", "addr1"), on("70", "addr1"), errSameAccount},
		"two accounts":                 {on("100", "addr1"), on("70", "addr2"), nil},
		"one without an address":       {on("100", "addr1"), on("70", ""), nil},
		"neither has an address":       {on("100", ""), on("70", ""), errAccountsUnsure},
		"no address to read":           {on("100", "addr1"), on("70", "?"), errAccountsUnsure},
	} {
		if err := separate(context.Background(), c.one, c.two); !errors.Is(err, c.want) {
			t.Errorf("%s: %v", name, err)
		}
	}
}

func still(context.Context) error { return nil }

func TestStrategyKeysAreSavedOnlyWhenProvenSeparate(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	cancel() // no request leaves the test
	m := managerWith("main-key")
	if err := m.ConfigureStrategyAccount(ctx, string(th), "main-key", "dummy", still); !errors.Is(err, errSameAccount) {
		t.Errorf("main key: %v", err)
	}
	if err := m.ConfigureStrategyAccount(ctx, string(th), "other-key", "dummy", still); !errors.Is(err, errAccountsUnsure) {
		t.Errorf("balances not read: %v", err)
	}
	if err := m.ConfigureStrategyAccount(ctx, "bitkub", "other-key", "dummy", still); err == nil {
		t.Error("saved for an exchange the kill switch cannot reach")
	}
	if err := managerWith("").ConfigureStrategyAccount(ctx, string(th), "other-key", "dummy", still); err == nil {
		t.Error("saved without main keys to compare with")
	}
	if _, own, _ := m.StrategyAccount(context.Background(), th); own {
		t.Error("refused keys are in use")
	}
}

func TestTheStrategyBotsKeysAreNotTakenForTheMainBot(t *testing.T) {
	m := managerWith("main-key")
	if err := m.CheckMainKeys(context.Background(), string(th), "strategy-key", "dummy", false); err != nil {
		t.Fatalf("one account: %v", err)
	}
	m.strategy.keys.use(string(th), &config.ExchangeAPIKey{APIKey: "strategy-key", APISecret: "dummy", Enabled: true})
	if err := m.CheckMainKeys(context.Background(), string(th), "strategy-key", "dummy", false); err == nil {
		t.Fatal("both on one account")
	}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if err := m.CheckMainKeys(ctx, string(th), "new-key", "dummy", false); !errors.Is(err, errAccountsUnsure) {
		t.Fatalf("not shown to be another account: %v", err)
	}
}

// Coins bought with the main keys of before are still on another account.
func TestOldMainKeysStayKnownAsAnotherAccount(t *testing.T) {
	m := managerWith("main-key")
	m.strategy.keys.use(string(th), &config.ExchangeAPIKey{APIKey: "strategy-key", APISecret: "dummy", Enabled: true})
	account, _, _ := m.StrategyAccount(context.Background(), th)
	old := m.AccountTag(string(th))
	m.strategy.proven[accountPair{th, old, account.AccountTag(string(th))}] = true
	m.use(string(th), &config.ExchangeAPIKey{APIKey: "next-key", APISecret: "dummy", Enabled: true})
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if got := m.SeparateAccounts(ctx, th, account); !slices.Equal(got, []string{old}) {
		t.Fatalf("got %v", got)
	}
}

func TestStoredMainKeysReplaceThoseOfTheEnvironment(t *testing.T) {
	m := managerWith("env-key")
	m.useStored([]database.ExchangeAPIKey{{Provider: string(th), APIKey: "stored"}, {Provider: strategyRow + string(th), APIKey: "strategy-key"}})
	if got := m.savedKey(th).APIKey; got != "stored" {
		t.Fatalf("got %q", got)
	}
}

// The keys of the environment may be old, and of the strategy bots' account.
func TestNoKeysAreUsedBeforeTheStoredOnesAreRead(t *testing.T) {
	pool, err := pgxpool.New(context.Background(), "host=127.0.0.1 port=1 connect_timeout=1 sslmode=disable")
	if err != nil {
		t.Fatal(err)
	}
	defer pool.Close()
	env := map[string]*config.ExchangeAPIKey{
		string(th): {APIKey: "env-key", APISecret: "dummy", Enabled: true},
		"bitkub":   {APIKey: "env-bitkub", APISecret: "dummy", Enabled: true},
	}
	m := NewExchangeManager(&config.ExchangeConfig{Provider: config.ExchangeBitkub, APIKeys: env}, database.NewAPIKeyRepository(pool))
	if m.HasKeys(th) || m.HasKeys(config.ExchangeBitkub) || m.binanceTH() != nil {
		t.Fatal("keys of the environment are used")
	}
	if _, _, err := m.StrategyAccount(context.Background(), th); err == nil {
		t.Fatal("the strategy bots go on without knowing their account")
	}
	m.takeStored([]database.ExchangeAPIKey{
		{Provider: string(th), APIKey: "stored"}, {Provider: strategyRow + string(th), APIKey: "strategy-key"}, {Provider: selectedRow, APIKey: string(th)},
	})
	if m.savedKey(th).APIKey != "stored" || m.savedKey(config.ExchangeBitkub).APIKey != "env-bitkub" {
		t.Fatal("the keys are not in place")
	}
	if m.GetCurrentProvider() != th {
		t.Fatal("the strategy bots' coins are on the exchange that was selected")
	}
}

// Without a stored selection the environment says which exchange is used, as before.
// It stays after the strategy keys are gone: the bots' coins are still there.
func TestTheStoredSelectionOutlivesARestart(t *testing.T) {
	m := managerWith("main-key")
	m.strategy.loaded = false
	m.takeStored(nil)
	if m.GetCurrentProvider() != th || m.strategy.keepsSelected() {
		t.Fatal("changed without a selection")
	}
	m.strategy.loaded = false
	m.takeStored([]database.ExchangeAPIKey{{Provider: selectedRow, APIKey: "bitkub"}})
	if m.GetCurrentProvider() != config.ExchangeBitkub || !m.strategy.keepsSelected() {
		t.Fatal("the selection is lost")
	}
}

// Main keys of the environment can become the strategy bots' own with a restart.
func TestNoStrategyOrderWithTheMainBotsKeys(t *testing.T) {
	m := managerWith("main-key")
	m.strategy.keys.use(string(th), m.apiKeys[string(th)])
	if _, err := m.PlaceForStrategy(context.Background(), th, m.AccountTag(string(th)), "BTCTHB", "SELL", 1, 100); !errors.Is(err, errSameAccount) {
		t.Fatalf("got %v", err)
	}
}

func TestNoStrategyOrderWhileTheAccountChanges(t *testing.T) {
	m := managerWith("main-key")
	tag := m.AccountTag(string(th))
	resume := m.PauseStrategyOrders()
	if _, err := m.PlaceForStrategy(context.Background(), th, tag, "BTCTHB", "SELL", 1, 100); !errors.Is(err, ErrOtherKeys) {
		t.Fatalf("paused: %v", err)
	}
	resume()
	ctx, cancel := context.WithCancel(context.Background())
	cancel() // no request leaves the test
	if _, err := m.PlaceForStrategy(ctx, th, tag, "BTCTHB", "SELL", 1, 100); errors.Is(err, ErrOtherKeys) {
		t.Fatalf("resumed: %v", err)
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
		"last digit differs":           {reads([]Balance{{Currency: "THB", Free: 0.3}}), reads([]Balance{{Currency: "THB", Free: 0.1, Locked: 0.2}}), errSameAccount},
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
			_, _ = w.Write([]byte(`{"balances":[{"asset":"THB","free":"` + balance + `","locked":"0"}],"address":"of-` + balance + `"}`))
		})
	}
	serve(m, "100")
	serve(m.strategy.keys, "50")
	account, _, _ := m.StrategyAccount(context.Background(), th)
	if !slices.Equal(m.SeparateAccounts(context.Background(), th, account), []string{m.AccountTag(string(th))}) {
		t.Fatal("two accounts not told apart")
	}
	before := calls
	if len(m.SeparateAccounts(context.Background(), th, account)) == 0 || calls != before {
		t.Fatal("compared again although proven")
	}

	m.strategy.keys.use(string(th), &config.ExchangeAPIKey{APIKey: "second-key-of-main", APISecret: "dummy", Enabled: true})
	serve(m.strategy.keys, "100")
	account, _, _ = m.StrategyAccount(context.Background(), th)
	if len(m.SeparateAccounts(context.Background(), th, account)) != 0 {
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
}

// strategyPair has a main and a strategy key; both accounts show address and balance.
func strategyPair(t *testing.T, name string, mainBalance, mainAddress string) (*ExchangeManager, *int) {
	t.Helper()
	orders := 0
	m := managerWith("main-" + name)
	m.strategy.keys.use(string(th), &config.ExchangeAPIKey{APIKey: "strategy-" + name, APISecret: "dummy", Enabled: true})
	serve := func(balance, address string) *BinanceTHAdapter {
		return newTestTHAdapter(t, func(w http.ResponseWriter, r *http.Request) {
			switch {
			case r.Method == http.MethodPost:
				orders++
				_, _ = w.Write([]byte(`{"symbol":"BTCTHB","orderId":7,"status":"NEW"}`))
			case r.URL.Path == "/api/v1/openOrders":
				_, _ = w.Write([]byte(`[{"symbol":"BTCTHB","orderId":7}]`))
			default:
				_, _ = w.Write([]byte(`{"balances":[{"asset":"THB","free":"` + balance + `","locked":"0"}],"address":"` + address + `"}`))
			}
		})
	}
	m.binanceTHAdapter = serve(mainBalance, mainAddress)
	m.strategy.keys.binanceTHAdapter = serve("50", "addr-strategy")
	return m, &orders
}

// Keys of the environment are compared before the strategy bots buy with theirs.
func TestStrategyBotsBuyOnlyOnceTheAccountsAreToldApart(t *testing.T) {
	ctx := context.Background()
	send := func(m *ExchangeManager, side string) error {
		_, err := m.PlaceForStrategy(ctx, th, m.strategy.keys.AccountTag(string(th)), "BTCTHB", side, 1, 100)
		return err
	}
	m, orders := strategyPair(t, "same", "50", "addr-strategy")
	if err := send(m, "BUY"); !errors.Is(err, errAccountsUnsure) || *orders != 0 {
		t.Fatalf("bought on one account: orders=%d err=%v", *orders, err)
	}
	if err := send(m, "SELL"); err != nil || *orders != 1 {
		t.Fatalf("a sell is held up: orders=%d err=%v", *orders, err)
	}
	m, orders = strategyPair(t, "two", "100", "addr-main")
	if err := send(m, "BUY"); err != nil || *orders != 1 {
		t.Fatalf("two accounts: orders=%d err=%v", *orders, err)
	}
}

func TestNoOrderWhileTheMainKeysChange(t *testing.T) {
	m, orders := strategyPair(t, "pause", "100", "addr-main")
	ctx := context.Background()
	if n, err := m.OpenOrderCount(ctx, th, "BTCTHB"); err != nil || n != 1 {
		t.Fatalf("open orders: %d %v", n, err)
	}
	resume := m.PauseOrders()
	_, main := m.Snapshot().PlaceOrderWithClientIDOn(ctx, th, "BTCTHB", "SELL", 1, 100, "grid-x-1")
	_, strategy := m.PlaceForStrategy(ctx, th, m.strategy.keys.AccountTag(string(th)), "BTCTHB", "SELL", 1, 100)
	_, direct := NewCurrentKeysExecutor(m).PlaceOrder(ctx, nil)
	if !errors.Is(main, ErrOtherKeys) || !errors.Is(strategy, ErrOtherKeys) || !errors.Is(direct, ErrOtherKeys) || *orders != 0 {
		t.Fatalf("sent=%d main=%v strategy=%v direct=%v", *orders, main, strategy, direct)
	}
	resume()
	if _, err := m.Snapshot().PlaceOrderWithClientIDOn(ctx, th, "BTCTHB", "SELL", 1, 100, "grid-x-2"); err != nil || *orders != 1 {
		t.Fatalf("resumed: %d %v", *orders, err)
	}
}

func TestTwoKeysOfOneAccountHaveOneReference(t *testing.T) {
	ref := func(name, address string) string {
		m, _ := strategyPair(t, name, "100", address)
		return m.AccountRef(context.Background(), th)
	}
	one, again, other := ref("ref1", "addr-a"), ref("ref2", "addr-a"), ref("ref3", "addr-b")
	if one == "" || one != again || one == other || ref("ref4", "") != "" {
		t.Fatalf("%q %q %q", one, again, other)
	}
}

func TestAnOrderWithoutAnAnswerMayStillAppear(t *testing.T) {
	m, _ := strategyPair(t, "unsure", "100", "addr-main")
	_, _ = m.Snapshot().PlaceOrderWithClientIDOn(context.Background(), th, "BTCTHB", "SELL", 1, 100, "grid-u-1")
	if m.OrderMayAppear(th) || !m.OrderSentLately(th) {
		t.Fatal("this one was answered")
	}
	m.binanceTHAdapter = newTestTHAdapter(t, func(w http.ResponseWriter, _ *http.Request) { w.WriteHeader(http.StatusBadGateway) })
	_, err := m.Snapshot().PlaceOrderWithClientIDOn(context.Background(), th, "BTCTHB", "SELL", 1, 100, "grid-u-2")
	if !IsOrderStateUnknown(err) || !m.OrderMayAppear(th) || m.OrderMayAppear(config.ExchangeBitkub) {
		t.Fatalf("err=%v", err)
	}
	m.unsureAt.Store(th, time.Now().Add(-unsureGrace))
	if m.OrderMayAppear(th) {
		t.Fatal("by now the list shows it")
	}
}

func TestAfterAStartAnOrderMayHaveBeenSentBefore(t *testing.T) {
	m := managerWith("main-start")
	m.NoteStart()
	if !m.OrderMayAppear(th) || !m.OrderSentLately(config.ExchangeBitkub) {
		t.Fatal("the restart forgot the orders of a moment ago")
	}
}
