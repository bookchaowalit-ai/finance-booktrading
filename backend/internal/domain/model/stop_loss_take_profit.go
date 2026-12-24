package model

import (
	"fmt"
	"math"
	"strings"
)

// StopLossTakeProfit is one user's exit rule for one symbol. The percentages
// are measured from the average price the bot bought at; a trailing stop is
// measured from the highest price seen since then. 0 means off.
type StopLossTakeProfit struct {
	UserID              string  `json:"userId"`
	Symbol              string  `json:"symbol"`
	StopLossPercent     float64 `json:"stopLossPercent"`
	TakeProfitPercent   float64 `json:"takeProfitPercent"`
	TrailingStop        bool    `json:"trailingStop"`
	TrailingStopPercent float64 `json:"trailingStopPercent"`
	Enabled             bool    `json:"enabled"`
}

// Reasons an exit rule closes a position.
const (
	ExitStopLoss     = "STOP_LOSS"
	ExitTrailingStop = "TRAILING_STOP"
	ExitTakeProfit   = "TAKE_PROFIT"
)

// NormalizeSymbol is the form exit rules are stored and looked up by.
func NormalizeSymbol(symbol string) string {
	return strings.ToUpper(strings.TrimSpace(symbol))
}

// Validate rejects a rule that could not do what the user asked for.
func (r StopLossTakeProfit) Validate() error {
	if r.Symbol == "" || len(r.Symbol) > 20 {
		return fmt.Errorf("symbol is required (at most 20 characters)")
	}
	for name, v := range map[string]float64{"stopLossPercent": r.StopLossPercent, "trailingStopPercent": r.TrailingStopPercent} {
		if math.IsNaN(v) || v < 0 || v >= 100 {
			return fmt.Errorf("%s must be at least 0 and below 100", name)
		}
	}
	if math.IsNaN(r.TakeProfitPercent) || math.IsInf(r.TakeProfitPercent, 0) || r.TakeProfitPercent < 0 {
		return fmt.Errorf("takeProfitPercent must be 0 or more")
	}
	if r.TrailingStop && r.TrailingStopPercent <= 0 {
		return fmt.Errorf("trailingStopPercent must be greater than 0 when the trailing stop is on")
	}
	if r.Enabled && r.StopLossPercent <= 0 && r.TakeProfitPercent <= 0 && !r.TrailingStop {
		return fmt.Errorf("an enabled rule needs a stop-loss, a take-profit or a trailing stop")
	}
	return nil
}

// ExitReason reports why a position bought at entry on average, whose highest
// price since then is peak, has to be closed at price ("" = keep it).
func (r StopLossTakeProfit) ExitReason(entry, peak, price float64) string {
	if !r.Enabled || entry <= 0 || price <= 0 {
		return ""
	}
	switch {
	case r.StopLossPercent > 0 && price <= entry*(1-r.StopLossPercent/100):
		return ExitStopLoss
	case r.TrailingStop && r.TrailingStopPercent > 0 && peak > 0 && price <= peak*(1-r.TrailingStopPercent/100):
		return ExitTrailingStop
	case r.TakeProfitPercent > 0 && price >= entry*(1+r.TakeProfitPercent/100):
		return ExitTakeProfit
	}
	return ""
}
