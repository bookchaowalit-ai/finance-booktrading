package http

import (
	"context"
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"trading-bot-system/backend/internal/domain/model"
)

// memorySLTP is a rule store without a database.
type memorySLTP struct {
	rules map[string]model.StopLossTakeProfit
	err   error
}

func (m *memorySLTP) Get(ctx context.Context, userID, symbol string) (*model.StopLossTakeProfit, error) {
	if rule, ok := m.rules[userID+":"+symbol]; ok && m.err == nil {
		return &rule, nil
	}
	return nil, m.err
}

func (m *memorySLTP) Save(ctx context.Context, rule model.StopLossTakeProfit) error {
	if m.err == nil {
		m.rules[rule.UserID+":"+rule.Symbol] = rule
	}
	return m.err
}

func (m *memorySLTP) Delete(ctx context.Context, userID, symbol string) error {
	delete(m.rules, userID+":"+symbol)
	return m.err
}

func sltpCall(t *testing.T, store *memorySLTP, method, path, body string) *httptest.ResponseRecorder {
	t.Helper()
	router := newMatrixRouter(t, nil)
	router.RegisterSLTPRoutes(NewSLTPHandler(store)) // a new handler each time, as after a restart
	req := httptest.NewRequest(method, path, strings.NewReader(body))
	req.Header.Set("Authorization", "Bearer "+matrixUserSession)
	req.RemoteAddr = "10.7.0.1:1"
	res := httptest.NewRecorder()
	router.ServeHTTP(res, req)
	return res
}

func TestSLTPIsReadBackAfterARestart(t *testing.T) {
	store := &memorySLTP{rules: map[string]model.StopLossTakeProfit{}}
	res := sltpCall(t, store, http.MethodPost, "/api/sltp",
		`{"symbol":"btcthb","stopLossPercent":5,"trailingStop":true,"trailingStopPercent":3,"enabled":true}`)
	if res.Code != http.StatusOK {
		t.Fatalf("save: %d %s", res.Code, res.Body.String())
	}
	res = sltpCall(t, store, http.MethodGet, "/api/sltp/BTCTHB", "")
	if res.Code != http.StatusOK || !strings.Contains(res.Body.String(), `"stopLossPercent":5`) ||
		!strings.Contains(res.Body.String(), `"enabled":true`) {
		t.Fatalf("read back: %d %s", res.Code, res.Body.String())
	}
	sltpCall(t, store, http.MethodDelete, "/api/sltp/BTCTHB", "")
	if res = sltpCall(t, store, http.MethodGet, "/api/sltp/BTCTHB", ""); !strings.Contains(res.Body.String(), `"enabled":false`) {
		t.Fatalf("after delete: %s", res.Body.String())
	}
}

func TestSLTPRefusesRulesThatWouldNotProtect(t *testing.T) {
	for _, body := range []string{
		`{"symbol":"","stopLossPercent":5,"enabled":true}`,
		`{"symbol":"BTCTHB","enabled":true}`,
		`{"symbol":"BTCTHB","stopLossPercent":-5,"enabled":true}`,
		`{"symbol":"BTCTHB","stopLossPercent":100,"enabled":true}`,
		`{"symbol":"BTCTHB","trailingStop":true,"enabled":true}`,
	} {
		store := &memorySLTP{rules: map[string]model.StopLossTakeProfit{}}
		if res := sltpCall(t, store, http.MethodPost, "/api/sltp", body); res.Code != http.StatusBadRequest || len(store.rules) != 0 {
			t.Errorf("%s: %d %s", body, res.Code, res.Body.String())
		}
	}
}

func TestSLTPFailedSaveIsNotReportedAsSaved(t *testing.T) {
	store := &memorySLTP{rules: map[string]model.StopLossTakeProfit{}, err: errors.New("database down")}
	if res := sltpCall(t, store, http.MethodPost, "/api/sltp", `{"symbol":"BTCTHB","stopLossPercent":5,"enabled":true}`); res.Code != http.StatusInternalServerError {
		t.Fatalf("save: %d", res.Code)
	}
	if res := sltpCall(t, store, http.MethodGet, "/api/sltp/BTCTHB", ""); res.Code != http.StatusInternalServerError {
		t.Fatalf("read: %d", res.Code)
	}
}
