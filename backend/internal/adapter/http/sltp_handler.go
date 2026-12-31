package http

import (
	"encoding/json"
	"net/http"
	"strings"

	"trading-bot-system/backend/internal/domain/model"
	"trading-bot-system/backend/internal/domain/repository"
)

// SLTPHandler manages stop-loss / take-profit rules. The bot loops read them
// from the same store (see service/exit_rules.go).
type SLTPHandler struct {
	store repository.StopLossTakeProfitRepository
}

// NewSLTPHandler creates the handler.
func NewSLTPHandler(store repository.StopLossTakeProfitRepository) *SLTPHandler {
	return &SLTPHandler{store: store}
}

// GetSLTP handles GET /api/sltp/{symbol}
func (h *SLTPHandler) GetSLTP(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		http.Error(w, "Method not allowed", http.StatusMethodNotAllowed)
		return
	}

	symbol := model.NormalizeSymbol(strings.TrimPrefix(r.URL.Path, "/api/sltp/"))
	if symbol == "" {
		http.Error(w, "Symbol required", http.StatusBadRequest)
		return
	}

	userID := getUserIDFromContext(r)
	rule, err := h.store.Get(r.Context(), userID, symbol)
	if err != nil {
		respondError(w, "Internal server error", err, http.StatusInternalServerError)
		return
	}
	if rule == nil {
		// Return default (disabled) config
		rule = &model.StopLossTakeProfit{UserID: userID, Symbol: symbol, Enabled: false}
	}

	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(rule)
}

// SetSLTP handles POST /api/sltp
func (h *SLTPHandler) SetSLTP(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "Method not allowed", http.StatusMethodNotAllowed)
		return
	}

	var rule model.StopLossTakeProfit
	if err := json.NewDecoder(r.Body).Decode(&rule); err != nil {
		http.Error(w, "Invalid request body", http.StatusBadRequest)
		return
	}
	rule.UserID = getUserIDFromContext(r)
	rule.Symbol = model.NormalizeSymbol(rule.Symbol)
	if err := rule.Validate(); err != nil {
		http.Error(w, err.Error(), http.StatusBadRequest)
		return
	}
	if err := h.store.Save(r.Context(), rule); err != nil {
		respondError(w, "Internal server error", err, http.StatusInternalServerError)
		return
	}

	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(http.StatusOK)
	json.NewEncoder(w).Encode(map[string]string{"status": "saved"})
}

// DeleteSLTP handles DELETE /api/sltp/{symbol}
func (h *SLTPHandler) DeleteSLTP(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodDelete {
		http.Error(w, "Method not allowed", http.StatusMethodNotAllowed)
		return
	}

	symbol := model.NormalizeSymbol(strings.TrimPrefix(r.URL.Path, "/api/sltp/"))
	if symbol == "" {
		http.Error(w, "Symbol required", http.StatusBadRequest)
		return
	}

	if err := h.store.Delete(r.Context(), getUserIDFromContext(r), symbol); err != nil {
		respondError(w, "Internal server error", err, http.StatusInternalServerError)
		return
	}

	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(map[string]string{"status": "deleted"})
}

// getUserIDFromContext returns the session user the router authenticated.
// It never trusts a client-supplied header (X-User-ID was spoofable).
func getUserIDFromContext(r *http.Request) string {
	if uid := sessionUserID(r); uid != "" {
		return uid
	}
	return "default"
}
