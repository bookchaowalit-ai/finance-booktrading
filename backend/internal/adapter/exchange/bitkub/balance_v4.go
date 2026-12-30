package bitkub

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"strings"
)

// balancesPath replaces the v3 wallet and balances endpoints.
const balancesPath = "/api/v4/wallet/balances"

type balanceRow struct {
	Symbol    string     `json:"symbol"`
	Currency  string     `json:"currency"`
	Asset     string     `json:"asset"`
	Available *flexFloat `json:"available"`
}

// AvailableBalance returns the balance of coin that is not locked in an order.
// A coin the answer does not name is an error, not zero: the caller must not
// take an answer it cannot read for an empty wallet.
func (c *Client) AvailableBalance(ctx context.Context, coin string) (float64, error) {
	status, raw, err := c.v3Do(ctx, http.MethodGet, balancesPath, nil, nil)
	if err != nil {
		return 0, fmt.Errorf("bitkub %s: %w", balancesPath, err)
	}
	var env struct {
		Code flexString      `json:"code"`
		Data json.RawMessage `json:"data"`
	}
	if status != http.StatusOK || json.Unmarshal(raw, &env) != nil || env.Code != "0" {
		return 0, fmt.Errorf("bitkub %s: HTTP %d, code %q", balancesPath, status, string(env.Code))
	}
	for _, row := range balanceRows(env.Data) {
		if row.Available == nil {
			continue
		}
		for _, name := range []string{row.Symbol, row.Currency, row.Asset} {
			if strings.EqualFold(name, coin) {
				return float64(*row.Available), nil
			}
		}
	}
	return 0, fmt.Errorf("bitkub %s: no balance for %s", balancesPath, coin)
}

// balanceRows reads a list of balances, a page with items, or an object keyed
// by coin.
func balanceRows(data []byte) []balanceRow {
	var rows []balanceRow
	if json.Unmarshal(data, &rows) == nil {
		return rows
	}
	var page struct {
		Items []balanceRow `json:"items"`
	}
	if json.Unmarshal(data, &page) == nil && page.Items != nil {
		return page.Items
	}
	var byCoin map[string]balanceRow
	if json.Unmarshal(data, &byCoin) != nil {
		return nil
	}
	rows = nil
	for name, row := range byCoin {
		row.Symbol = name
		rows = append(rows, row)
	}
	return rows
}
