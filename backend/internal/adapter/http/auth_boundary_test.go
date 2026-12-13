package http

import (
	"context"
	"net/http"
	"net/http/httptest"
	"strconv"
	"strings"
	"testing"
	"time"
)

func TestSensitiveRoutesRequireSession(t *testing.T) {
	paths := []string{"/api/paper", "/api/trade", "/api/metrics", "/api/journal", "/api/bot", "/api/portfolio", "/api/trades", "/api/performance", "/api/exchange", "/api/orders", "/api/notifications", "/api/settings", "/api/price-alerts", "/api/risk", "/api/poly-paper", "/api/command-center", "/api/real-grid", "/api/dashboard", "/api/auth/login/extra", "/api/health/private"}
	sessions := &memorySessionStore{}
	_ = sessions.SetSession(context.Background(), "fixture-session", "fixture-user", time.Hour)
	mux := http.NewServeMux()
	mux.HandleFunc("/", func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(http.StatusNoContent) })
	router := &Router{mux: mux, authHandler: &AuthHandler{sessions: sessions}}
	for _, path := range paths {
		for _, method := range []string{http.MethodGet, http.MethodPost} {
			for _, token := range []string{"", "invalid-session", "fixture-session"} {
				req := httptest.NewRequest(method, path, nil)
				if token != "" {
					req.Header.Set("Authorization", "Bearer "+token)
				}
				// Use distinct clients to keep the authentication assertion independent of rate limiting.
				req.RemoteAddr = path + method + token + ":1234"
				res := httptest.NewRecorder()
				router.ServeHTTP(res, req)
				want := http.StatusUnauthorized
				if token == "fixture-session" {
					// These paths are not in routeAccess: reads need a
					// session, writes need an admin (fail closed).
					want = http.StatusNoContent
					if method != http.MethodGet {
						want = http.StatusForbidden
					}
				}
				if res.Code != want {
					t.Fatalf("%s %s token-present=%t: got %d want %d", method, path, token != "", res.Code, want)
				}
			}
		}
	}
}

// A signed-in non-admin ("trader") must not reach any route that places or
// cancels real orders, starts bots, changes exchange keys or changes
// server-wide settings; the handler must not even run. An admin session on the
// same routes gets through, so the 403 comes from the role, not the session.
func TestRoleNonAdminCannotCallExecutionOrSettingsRoutes(t *testing.T) {
	// path, when set, is the concrete URL sent; otherwise the pattern is used.
	routes := []struct{ method, pattern, path string }{
		{http.MethodPost, "/api/trade/order", ""},
		{http.MethodPost, "/api/trade/cancel-order", ""},
		{http.MethodPost, "/api/orders", ""},
		{http.MethodDelete, "/api/orders/", ""},
		{http.MethodPost, "/api/bot/start", ""},
		{http.MethodPost, "/api/bot/stop", ""},
		{http.MethodPost, "/api/trading/configure", ""},
		{http.MethodPost, "/api/trading/start", ""},
		{http.MethodPost, "/api/trading/stop", ""},
		{http.MethodPost, "/api/exchange/set", ""},
		{http.MethodPost, "/api/exchange/configure", ""},
		{http.MethodDelete, "/api/exchange/configure", ""},
		{http.MethodPost, "/api/paper/order", ""},
		{http.MethodPost, "/api/paper/cancel", ""},
		{http.MethodPost, "/api/paper/reset", ""},
		{http.MethodPost, "/api/paper/update-price", ""},
		{http.MethodPost, "/api/paper/seed", ""},
		{http.MethodPost, "/api/alerts/config", ""},
		{http.MethodPost, "/api/settings/preferences", ""},
		{http.MethodPost, "/api/settings/import", ""},
		{http.MethodPost, "/api/settings/reset", ""},
		{http.MethodPost, "/api/settings/export", ""},
		{http.MethodPost, "/api/risk/config", ""},
		{http.MethodPost, "/api/dex/provider/switch", ""},
		// A real strategy execution endpoint the production proxy forwards.
		{http.MethodPost, StrategyProxyPrefix + "/", StrategyProxyPrefix + "/api/real-grid/kill"},
	}
	router := newMatrixRouter(t, nil)
	reached := map[string]int{}
	for _, route := range routes {
		p := route.pattern
		if _, ok := reached[p]; ok {
			continue // one handler per pattern; ServeMux panics on a duplicate
		}
		reached[p] = 0
		router.mux.HandleFunc(p, func(w http.ResponseWriter, r *http.Request) {
			reached[p]++
			w.WriteHeader(http.StatusNoContent)
		})
	}
	for i, r := range routes {
		path := r.path
		if path == "" {
			path = r.pattern
			if path[len(path)-1] == '/' {
				path += "x"
			}
		}
		if strings.HasPrefix(path, StrategyProxyPrefix+"/") {
			// The stub stands in for the proxy; make sure the production
			// proxy would forward this path rather than reject it.
			pr := httptest.NewRequest(r.method, path, nil)
			if _, _, status := strategyUpstreamPath(pr); status != 0 {
				t.Fatalf("%s is rejected by the strategy proxy (%d); use a forwarded path", path, status)
			}
		}
		for _, c := range []struct {
			session string
			want    int
		}{{matrixUserSession, http.StatusForbidden}, {matrixAdminSession, http.StatusNoContent}} {
			before := reached[r.pattern]
			req := httptest.NewRequest(r.method, path, nil)
			req.Header.Set("Authorization", "Bearer "+c.session)
			req.RemoteAddr = "10.6." + strconv.Itoa(i) + "." + strconv.Itoa(len(c.session)) + ":1"
			res := httptest.NewRecorder()
			router.ServeHTTP(res, req)
			if res.Code != c.want {
				t.Errorf("%s %s with %s: got %d want %d", r.method, path, c.session, res.Code, c.want)
			}
			if c.want == http.StatusForbidden && reached[r.pattern] != before {
				t.Errorf("%s %s: handler ran for a non-admin", r.method, path)
			}
		}
	}
}

func TestPublicRoutesAreExact(t *testing.T) {
	for _, path := range []string{"/api/auth/login", "/api/auth/register", "/api/auth/config", "/api/health"} {
		if !isPublicRoute(path) {
			t.Fatalf("bootstrap endpoint protected: %s", path)
		}
		if isPublicRoute(path + "/extra") {
			t.Fatalf("public prefix bypass: %s", path)
		}
	}
}

func TestMemorySessionLifecycle(t *testing.T) {
	store := &memorySessionStore{}
	ctx := context.Background()
	_ = store.SetSession(ctx, "fixture", "user", time.Hour)
	if user, ok := store.GetSession(ctx, "fixture"); !ok || user != "user" {
		t.Fatal("valid session rejected")
	}
	// Force expiry deterministically, without sleeping.
	store.expires["fixture"] = time.Now().Add(-time.Second)
	if _, ok := store.GetSession(ctx, "fixture"); ok {
		t.Fatal("expired session accepted")
	}
	if len(store.tokens) != 0 || len(store.expires) != 0 {
		t.Fatal("expired session not removed")
	}
	for _, ttl := range []time.Duration{0, -time.Hour} {
		_ = store.SetSession(ctx, "fixture", "user", ttl)
		if _, ok := store.GetSession(ctx, "fixture"); ok {
			t.Fatal("nonpositive TTL accepted")
		}
	}
	_ = store.SetSession(ctx, "fixture", "user", time.Hour)
	store.DeleteSession(ctx, "fixture")
	if _, ok := store.GetSession(ctx, "fixture"); ok {
		t.Fatal("revoked session accepted")
	}
}
