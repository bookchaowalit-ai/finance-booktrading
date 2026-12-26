package repository

import (
	"context"
	"os"
	"testing"

	"trading-bot-system/backend/internal/domain/model"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

// Runs only when BOOKTRADING_TEST_DATABASE_URL points at a throwaway
// database that already has the stop_loss_take_profit table (migration 005).
// Rows use random user IDs and are deleted afterwards.
func TestSLTPRepositoryAgainstPostgres(t *testing.T) {
	dsn := os.Getenv("BOOKTRADING_TEST_DATABASE_URL")
	if dsn == "" {
		t.Skip("BOOKTRADING_TEST_DATABASE_URL not set")
	}
	ctx := context.Background()
	cfg, err := pgxpool.ParseConfig(dsn)
	if err != nil {
		t.Fatalf("parse: %v", err)
	}
	cfg.MaxConns = 1
	cfg.ConnConfig.DefaultQueryExecMode = pgx.QueryExecModeExec
	pool, err := pgxpool.NewWithConfig(ctx, cfg)
	if err != nil {
		t.Fatalf("connect: %v", err)
	}
	t.Cleanup(pool.Close)
	repo := NewPostgresSLTPRepository(pool)
	user := uuid.NewString()
	t.Cleanup(func() { _, _ = pool.Exec(ctx, `DELETE FROM stop_loss_take_profit WHERE user_id = $1`, user) })

	if got, err := repo.Get(ctx, user, "BTCTHB"); got != nil || err != nil {
		t.Fatalf("no rule yet: %+v, %v", got, err)
	}
	rule := model.StopLossTakeProfit{UserID: user, Symbol: "BTCTHB", StopLossPercent: 5, Enabled: true}
	if err := repo.Save(ctx, rule); err != nil {
		t.Fatalf("Save: %v", err)
	}
	rule.StopLossPercent, rule.TrailingStop, rule.TrailingStopPercent = 0, true, 2.5
	if err := repo.Save(ctx, rule); err != nil {
		t.Fatalf("Save again: %v", err)
	}
	if got, err := repo.Get(ctx, user, "btcthb"); err != nil || got == nil || *got != rule {
		t.Fatalf("Get = %+v, %v; want %+v", got, err, rule)
	}
	if got, err := repo.Get(ctx, uuid.NewString(), "BTCTHB"); got != nil || err != nil {
		t.Fatalf("another user's rule: %+v, %v", got, err)
	}
	if err := repo.Delete(ctx, user, "BTCTHB"); err != nil {
		t.Fatalf("Delete: %v", err)
	}
	if got, err := repo.Get(ctx, user, "BTCTHB"); got != nil || err != nil {
		t.Fatalf("after delete: %+v, %v", got, err)
	}
}
