package repository

import (
	"context"
	"os"
	"testing"

	"trading-bot-system/backend/internal/domain/model"
	"trading-bot-system/backend/internal/domain/repository"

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

// As above, with the bot_positions table (migration 026).
func TestPositionStoreAgainstPostgres(t *testing.T) {
	dsn := os.Getenv("BOOKTRADING_TEST_DATABASE_URL")
	if dsn == "" {
		t.Skip("BOOKTRADING_TEST_DATABASE_URL not set")
	}
	ctx := context.Background()
	pool, err := pgxpool.New(ctx, dsn)
	if err != nil {
		t.Fatalf("connect: %v", err)
	}
	t.Cleanup(pool.Close)
	repo, ok := NewPostgresBotStatusRepository(pool).(repository.PositionStore)
	if !ok {
		t.Fatal("the bot status repository stores no positions")
	}
	symbol := "T" + uuid.NewString()[:8]
	t.Cleanup(func() { _ = repo.DeletePosition(ctx, "GRID", symbol) })
	find := func() string {
		rows, err := repo.ListPositions(ctx)
		if err != nil {
			t.Fatalf("List: %v", err)
		}
		for _, p := range rows {
			if p.Symbol == symbol && p.Mode == "GRID" {
				return string(p.State)
			}
		}
		return ""
	}
	for _, state := range []string{`{"quantity": 1}`, `{"quantity": 0.12345678}`} {
		if err := repo.SavePosition(ctx, "GRID", symbol, []byte(state)); err != nil {
			t.Fatalf("Save: %v", err)
		}
		if got := find(); got != state {
			t.Fatalf("got %q, want %q", got, state)
		}
	}
	if err := repo.DeletePosition(ctx, "GRID", symbol); err != nil {
		t.Fatalf("Delete: %v", err)
	}
	if got := find(); got != "" {
		t.Fatalf("after delete: %q", got)
	}
}
