package service

import (
	"context"
	"testing"
	"time"

	"trading-bot-system/backend/internal/domain/model"
	"trading-bot-system/backend/internal/domain/repository"
)

type savedGoal struct {
	repository.FinanceGoalRepository
	goal model.FinanceGoal
}

func (r *savedGoal) GetByID(context.Context, string) (*model.FinanceGoal, error) {
	g := r.goal
	return &g, nil
}
func (r *savedGoal) UpdateProgress(_ context.Context, _ string, amount float64, _ bool) error {
	r.goal.CurrentAmount += amount
	return nil
}
func (r *savedGoal) CompleteIfReached(context.Context, string) error {
	if r.goal.CurrentAmount >= r.goal.TargetAmount {
		r.goal.Status = model.GoalStatusCompleted
	}
	return nil
}
func (r *savedGoal) Update(_ context.Context, g *model.FinanceGoal) error {
	r.goal = *g
	return nil
}

func TestContributionThatReachesTheTargetIsKept(t *testing.T) {
	repo := &savedGoal{goal: model.FinanceGoal{CurrentAmount: 900, TargetAmount: 1000, Status: model.GoalStatusActive}}
	if err := NewFinanceGoalService(repo).AddToGoal(context.Background(), "g", 100); err != nil {
		t.Fatal(err)
	}
	if repo.goal.CurrentAmount != 1000 || repo.goal.Status != model.GoalStatusCompleted {
		t.Fatalf("got %v %v, want 1000 completed", repo.goal.CurrentAmount, repo.goal.Status)
	}
}

type sharedCategory struct {
	repository.FinanceTransactionRepository
}

func (sharedCategory) GetByCategoryID(_ context.Context, userID, _ string, _, _ time.Time) ([]*model.FinanceTransaction, error) {
	spent := map[string]float64{"me": 40, "someone else": 500}
	return []*model.FinanceTransaction{{UserID: userID, Amount: spent[userID]}}, nil
}

func TestBudgetCountsOnlyItsOwnersSpending(t *testing.T) {
	category := "shared"
	status, err := NewFinanceBudgetService(nil, sharedCategory{}).GetBudgetStatus(context.Background(),
		&model.FinanceBudget{UserID: "me", CategoryID: &category, Amount: 100})
	if err != nil || status.SpentAmount != 40 {
		t.Fatalf("got %+v %v, want 40 spent", status, err)
	}
}

type spendingPeriod struct {
	repository.FinanceTransactionRepository
	days float64
}

func (r *spendingPeriod) GetTotalByType(_ context.Context, _ string, _ model.TransactionType, from, to time.Time) (float64, error) {
	r.days = to.Sub(from).Hours() / 24
	return 10, nil
}

func TestWeeklyBudgetIsMeasuredOverAWeek(t *testing.T) {
	seen := &spendingPeriod{}
	_, err := NewFinanceBudgetService(nil, seen).GetBudgetStatus(context.Background(), &model.FinanceBudget{Period: model.BudgetPeriodWeekly, Amount: 100})
	if err != nil || seen.days != 7 {
		t.Fatalf("got %v days, %v", seen.days, err)
	}
}
