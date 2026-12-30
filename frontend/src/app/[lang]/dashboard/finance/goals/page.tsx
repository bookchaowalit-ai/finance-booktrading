/**
 * Finance Goals Page - Real API Only
 * Set and track financial goals
 */
'use client';

import { useState, useEffect, useCallback } from 'react';
import { useTranslation } from '@/i18n/translations';
import { useToast } from '@/components/ui/Toast';
import Card from '@/components/ui/Card';
import Button from '@/components/ui/Button';
import Badge from '@/components/ui/Badge';
import EmptyState from '@/components/EmptyState';
import LoadFailed from '@/components/LoadFailed';
import { dayToTime } from '@/services/fieldNames';
import { financeApi } from '@/services/financeApi';
import type { FinanceGoal, GoalPriority } from '@/types/finance';
import { Flag, Plus, X, Check, Target, DollarSign, Calendar } from 'lucide-react';

export default function FinanceGoalsPage() {
  const { t } = useTranslation();
  const { success, error: showError, warning } = useToast();

  const [goals, setGoals] = useState<FinanceGoal[]>([]);
  const [hasError, setHasError] = useState(false);
  const [saving, setSaving] = useState(false);
  const [loading, setLoading] = useState(true);
  const [showModal, setShowModal] = useState(false);

  const [formData, setFormData] = useState({
    name: '',
    targetAmount: 0,
    currentAmount: 0,
    deadline: '',
    priority: 'medium',
  });

  const loadGoals = useCallback(async () => {
    try {
      setLoading(true);
      setGoals((await financeApi.getGoals()).map((row) => row.goal));
      setHasError(false);
    } catch {
      setHasError(true);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadGoals();
  }, [loadGoals]);

  const handleSave = async () => {
    if (!formData.name || formData.targetAmount <= 0) {
      warning('Please fill in required fields');
      return;
    }

    if (saving) return;
    setSaving(true);
    const { deadline, priority, ...rest } = formData;
    try {
      await financeApi.createGoal({ ...rest, type: 'savings', priority: priority as GoalPriority, targetDate: dayToTime(deadline) });
      success('Goal created');
      setShowModal(false);
      setFormData({ name: '', targetAmount: 0, currentAmount: 0, deadline: '', priority: 'medium' });
      await loadGoals();
    } catch (err: any) {
      showError(err.message || 'Failed to save goal');
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (id: string) => {
    if (!confirm('Delete this goal?')) return;
    try {
      await financeApi.deleteGoal(id);
      success('Goal deleted');
      await loadGoals();
    } catch (err: any) {
      showError(err.message || 'Failed to delete goal');
    }
  };

  const addMoney = async (id: string, amount: number) => {
    try {
      await financeApi.addToGoal(id, amount);
      success('Money added');
      await loadGoals();
    } catch (err: any) {
      showError(err.message || 'Failed to add money');
    }
  };

  const formatCurrency = (amount: number, currency = 'THB') => {
    return new Intl.NumberFormat('th-TH', { style: 'currency', currency, minimumFractionDigits: 0 }).format(amount);
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center min-h-[60vh]">
        <div className="text-center">
          <div className="w-16 h-16 border-4 border-purple-200 border-t-purple-600 rounded-full animate-spin mx-auto mb-4" />
          <p className="text-gray-600 dark:text-gray-400">Loading goals...</p>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {hasError && <LoadFailed onRetry={loadGoals} />}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 dark:text-white">Goals</h1>
          <p className="text-gray-500 dark:text-gray-400">Track your financial goals</p>
        </div>
        <Button onClick={() => setShowModal(true)} leftIcon={<Plus className="w-4 h-4" />}>Add Goal</Button>
      </div>

      {goals.length === 0 ? (
        <EmptyState icon={<Flag className="w-16 h-16 text-gray-300 dark:text-gray-600" />} title="No Goals Yet" description="Set your first financial goal" action={{ label: "Add Goal", onClick: () => setShowModal(true) }} />
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {goals.map((goal) => {
            const progress = goal.targetAmount > 0 ? ((goal.currentAmount || 0) / goal.targetAmount) * 100 : 0;
            const daysLeft = goal.targetDate ? Math.max(0, Math.ceil((new Date(goal.targetDate).getTime() - Date.now()) / 86400000)) : null;

            return (
              <Card key={goal.id} variant="elevated" className="p-6">
                <div className="flex items-start justify-between mb-4">
                  <div>
                    <h3 className="font-bold text-gray-900 dark:text-white">{goal.name}</h3>
                    <Badge variant={goal.priority === 'high' ? 'error' : goal.priority === 'medium' ? 'warning' : 'success'} size="sm">
                      {goal.priority}
                    </Badge>
                  </div>
                  <div className="flex gap-1">
                    <button onClick={() => goal.id && addMoney(goal.id, 1000)} className="p-1.5 text-green-600 hover:text-green-700 rounded" title={`Add 1,000 ${goal.currency || 'THB'}`}><DollarSign className="w-4 h-4" /></button>
                    <button onClick={() => goal.id && handleDelete(goal.id)} className="p-1.5 text-gray-400 hover:text-red-500 rounded"><X className="w-4 h-4" /></button>
                  </div>
                </div>

                <div className="mb-3">
                  <div className="flex items-center justify-between text-sm mb-1">
                    <span className="text-gray-500 dark:text-gray-400">Progress</span>
                    <span className="font-bold text-gray-900 dark:text-white">{progress.toFixed(0)}%</span>
                  </div>
                  <div className="h-2 bg-gray-200 dark:bg-gray-700 rounded-full overflow-hidden">
                    <div className="h-full bg-purple-500 rounded-full" style={{ width: `${Math.min(progress, 100)}%` }} />
                  </div>
                </div>

                <div className="flex items-center justify-between text-sm">
                  <span className="text-gray-500 dark:text-gray-400">{formatCurrency(goal.currentAmount || 0, goal.currency || 'THB')}</span>
                  <span className="font-bold text-gray-900 dark:text-white">{formatCurrency(goal.targetAmount, goal.currency || 'THB')}</span>
                </div>

                {daysLeft !== null && (
                  <div className="flex items-center gap-2 text-xs text-gray-500 mt-2">
                    <Calendar className="w-3 h-3" />
                    {daysLeft} days remaining
                  </div>
                )}
              </Card>
            );
          })}
        </div>
      )}

      {showModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm p-4">
          <div className="bg-white dark:bg-gray-800 rounded-2xl shadow-2xl w-full max-w-md">
            <div className="flex items-center justify-between p-6 border-b border-gray-200 dark:border-gray-700">
              <h2 className="text-lg font-bold text-gray-900 dark:text-white">Add Goal</h2>
              <button onClick={() => setShowModal(false)} className="text-gray-400 hover:text-gray-600"><X className="w-5 h-5" /></button>
            </div>
            <div className="p-6 space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">Goal Name</label>
                <input type="text" className="w-full px-3 py-2 border dark:border-gray-600 rounded-lg bg-white dark:bg-gray-700 text-gray-900 dark:text-white" value={formData.name} onChange={(e) => setFormData({ ...formData, name: e.target.value })} placeholder="e.g. Emergency Fund" />
              </div>
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">Target Amount</label>
                  <input type="number" className="w-full px-3 py-2 border dark:border-gray-600 rounded-lg bg-white dark:bg-gray-700 text-gray-900 dark:text-white" value={formData.targetAmount} onChange={(e) => setFormData({ ...formData, targetAmount: parseFloat(e.target.value) || 0 })} />
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">Current Amount</label>
                  <input type="number" className="w-full px-3 py-2 border dark:border-gray-600 rounded-lg bg-white dark:bg-gray-700 text-gray-900 dark:text-white" value={formData.currentAmount} onChange={(e) => setFormData({ ...formData, currentAmount: parseFloat(e.target.value) || 0 })} />
                </div>
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">Deadline</label>
                <input type="date" className="w-full px-3 py-2 border dark:border-gray-600 rounded-lg bg-white dark:bg-gray-700 text-gray-900 dark:text-white" value={formData.deadline} onChange={(e) => setFormData({ ...formData, deadline: e.target.value })} />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">Priority</label>
                <select className="w-full px-3 py-2 border dark:border-gray-600 rounded-lg bg-white dark:bg-gray-700 text-gray-900 dark:text-white" value={formData.priority} onChange={(e) => setFormData({ ...formData, priority: e.target.value })}>
                  <option value="low">Low</option>
                  <option value="medium">Medium</option>
                  <option value="high">High</option>
                </select>
              </div>
            </div>
            <div className="flex justify-end gap-3 p-6 border-t border-gray-200 dark:border-gray-700">
              <Button variant="ghost" onClick={() => setShowModal(false)}>Cancel</Button>
              <Button onClick={handleSave} disabled={saving} leftIcon={<Check className="w-4 h-4" />}>Create Goal</Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
