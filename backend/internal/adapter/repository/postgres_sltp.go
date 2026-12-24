package repository

import (
	"context"
	"errors"

	"trading-bot-system/backend/internal/domain/model"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

// PostgresSLTPRepository stores exit rules in stop_loss_take_profit
// (migration 005).
type PostgresSLTPRepository struct {
	pool *pgxpool.Pool
}

// NewPostgresSLTPRepository creates the repository.
func NewPostgresSLTPRepository(pool *pgxpool.Pool) *PostgresSLTPRepository {
	return &PostgresSLTPRepository{pool: pool}
}

// Get returns the rule of userID for symbol, or nil when there is none.
func (r *PostgresSLTPRepository) Get(ctx context.Context, userID, symbol string) (*model.StopLossTakeProfit, error) {
	rule := model.StopLossTakeProfit{UserID: userID, Symbol: model.NormalizeSymbol(symbol)}
	err := r.pool.QueryRow(ctx, `
		SELECT COALESCE(stop_loss_percent, 0), COALESCE(take_profit_percent, 0),
		       trailing_stop, COALESCE(trailing_stop_percent, 0), enabled
		FROM stop_loss_take_profit WHERE user_id = $1 AND symbol = $2
	`, userID, rule.Symbol).Scan(&rule.StopLossPercent, &rule.TakeProfitPercent,
		&rule.TrailingStop, &rule.TrailingStopPercent, &rule.Enabled)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &rule, nil
}

// Save creates or replaces the rule of its user and symbol. The price columns
// stay empty: exits are measured from the bot's own buy price.
func (r *PostgresSLTPRepository) Save(ctx context.Context, rule model.StopLossTakeProfit) error {
	_, err := r.pool.Exec(ctx, `
		INSERT INTO stop_loss_take_profit
			(user_id, symbol, stop_loss_percent, take_profit_percent, trailing_stop, trailing_stop_percent, enabled)
		VALUES ($1, $2, $3, $4, $5, $6, $7)
		ON CONFLICT (user_id, symbol) DO UPDATE SET
			stop_loss_percent = EXCLUDED.stop_loss_percent,
			take_profit_percent = EXCLUDED.take_profit_percent,
			stop_loss_price = NULL,
			take_profit_price = NULL,
			trailing_stop = EXCLUDED.trailing_stop,
			trailing_stop_percent = EXCLUDED.trailing_stop_percent,
			enabled = EXCLUDED.enabled
	`, rule.UserID, model.NormalizeSymbol(rule.Symbol), rule.StopLossPercent, rule.TakeProfitPercent,
		rule.TrailingStop, rule.TrailingStopPercent, rule.Enabled)
	return err
}

// Delete removes the rule of userID for symbol; no rule is not an error.
func (r *PostgresSLTPRepository) Delete(ctx context.Context, userID, symbol string) error {
	_, err := r.pool.Exec(ctx, `DELETE FROM stop_loss_take_profit WHERE user_id = $1 AND symbol = $2`,
		userID, model.NormalizeSymbol(symbol))
	return err
}
