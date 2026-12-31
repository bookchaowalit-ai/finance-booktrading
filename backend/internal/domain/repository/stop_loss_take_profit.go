package repository

import (
	"context"

	"trading-bot-system/backend/internal/domain/model"
)

// StopLossTakeProfitRepository stores exit rules per user and symbol.
type StopLossTakeProfitRepository interface {
	// Get returns nil without an error when the user has no rule for symbol.
	Get(ctx context.Context, userID, symbol string) (*model.StopLossTakeProfit, error)
	Save(ctx context.Context, rule model.StopLossTakeProfit) error
	Delete(ctx context.Context, userID, symbol string) error
}
