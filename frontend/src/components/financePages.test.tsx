import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import React from 'react';

const toast = { success: vi.fn(), error: vi.fn(), warning: vi.fn() };
vi.mock('@/components/ui/Toast', () => ({ useToast: () => toast }));
vi.mock('next/navigation', () => ({ useRouter: () => ({}), usePathname: () => '/en/dashboard/finance' }));

import AccountsPage from '@/app/[lang]/dashboard/finance/accounts/page';
import AssetsPage from '@/app/[lang]/dashboard/finance/assets/page';
import BudgetsPage from '@/app/[lang]/dashboard/finance/budgets/page';
import DiaryPage from '@/app/[lang]/dashboard/finance/diary/page';
import GoalsPage from '@/app/[lang]/dashboard/finance/goals/page';
import { api } from '@/services/api';
import { financeApi } from '@/services/financeApi';

const pages = { accounts: AccountsPage, assets: AssetsPage, budgets: BudgetsPage, diary: DiaryPage, goals: GoalsPage };
const answer = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
let calls: Array<{ method: string; path: string; body: any }>;
let respond: (method: string, path: string) => Response;

beforeEach(() => {
  calls = [];
  respond = () => answer(null);
  vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
    const call = { method: init?.method ?? 'GET', path: String(url).replace(/^https?:\/\/[^/]+/, ''), body: init?.body ? JSON.parse(String(init.body)) : undefined };
    calls.push(call);
    return respond(call.method, call.path);
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe('finance pages keep what is entered on the server', () => {
  for (const [name, Page] of Object.entries(pages)) {
    it(`${name}: a failed load is reported, not shown as an empty list`, async () => {
      respond = () => answer({ error: 'down' }, 500);
      render(<Page />);
      expect(await screen.findByRole('alert')).toHaveTextContent('could not be loaded');
    });
  }

  it('shows saved goals and adds money through the server', async () => {
    const goal = { id: 'g1', name: 'House', target_amount: 1000, current_amount: 250, priority: 'high' };
    respond = (method) => answer(method === 'GET' ? [{ goal, progress: {} }] : goal);
    render(<GoalsPage />);
    expect(await screen.findByText('House')).toBeInTheDocument();
    fireEvent.click(screen.getByTitle(/Add 1,000 THB/));
    await waitFor(() => expect(toast.success).toHaveBeenCalled());
    expect(calls).toContainEqual({ method: 'POST', path: '/api/finance/goals/g1/add', body: { amount: 1000 } });
  });

  it('does not report success when the server refuses an entry', async () => {
    respond = (method) => (method === 'GET' ? answer([]) : answer({ error: 'no' }, 500));
    render(<DiaryPage />);
    fireEvent.click((await screen.findAllByText('Add Entry'))[0]);
    fireEvent.change(screen.getByPlaceholderText('Title'), { target: { value: 'Today' } });
    fireEvent.click(screen.getByText('Save Entry'));
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(toast.success).not.toHaveBeenCalled();
    expect(calls.find((c) => c.method === 'POST')?.body).toMatchObject({ title: 'Today', mood: 'neutral' });
  });

  it('says that deleting an account deletes its transactions', async () => {
    respond = () => answer([{ id: 'a1', name: 'Main', type: 'cash', balance: 1 }]);
    const ask = vi.fn((_message?: string) => false);
    vi.stubGlobal('confirm', ask);
    render(<AccountsPage />);
    const card = (await screen.findByText('Main')).closest('.pl-3')!;
    const buttons = card.querySelectorAll('button');
    fireEvent.click(buttons[buttons.length - 1]);
    expect(ask).toHaveBeenCalledWith(expect.stringContaining('transaction history'));
    expect(calls.some((c) => c.method === 'DELETE')).toBe(false);
  });

  it('sends the calculator fields as their handlers read them', async () => {
    const savings = { targetAmount: 1, currentAmount: 0, monthlyContribution: 1, annualRate: 2 };
    const roi = { initialInvestment: 1, finalValue: 2 };
    const allocation = { age: 30, riskTolerance: 'low' as const };
    await financeApi.calculateSavingsGoal(savings);
    await financeApi.calculateROI(roi);
    await financeApi.calculateAssetAllocation(allocation);
    expect(calls.map((c) => c.body)).toEqual([savings, roi, allocation]);
  });

  it('turns the field names both ways', async () => {
    respond = () => answer({ net_worth: 5, spending_by_category: [{ category_name: 'Food' }] });
    expect(await financeApi.getDashboard()).toEqual({ netWorth: 5, spendingByCategory: [{ categoryName: 'Food' }] });
    await financeApi.createAccount({ name: 'A', type: 'cash', currency: 'THB', balance: 1, includeInNetWorth: true });
    expect(calls.at(-1)?.body).toEqual({ name: 'A', type: 'cash', currency: 'THB', balance: 1, include_in_net_worth: true });
  });
});

describe('calls to the API', () => {
  // A 401 signs the user out, so a call that forgets the session does too.
  it('carry the session even when the caller names no headers', async () => {
    localStorage.setItem('auth_token', 'signed-in');
    const sent: Array<{ url: string; headers: Headers }> = [];
    vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
      sent.push({ url: String(url), headers: new Headers(init?.headers) });
      return answer([]);
    });
    await Promise.all([api.getPaperPortfolio(), api.getPaperOpenOrders(), api.getPaperHistory(), api.getPriceAlerts(), api.getNotifications()]);
    localStorage.removeItem('auth_token');
    expect(sent).toHaveLength(5);
    for (const { url, headers } of sent) {
      expect(headers.get('authorization'), url).toBe('Bearer signed-in');
      expect(headers.get('content-type'), url).toBe('application/json');
    }
  });

  it('renaming an account leaves its balance to the server', async () => {
    const account = { id: 'a1', name: 'Wallet', type: 'cash', currency: 'THB', balance: 500 };
    respond = (method) => answer(method === 'GET' ? [account] : account);
    const { container } = render(<AccountsPage />);
    await screen.findByText('Wallet');
    const edit = [...container.querySelectorAll('button')].find((b) => /lucide-(pen|edit)/.test(b.innerHTML));
    fireEvent.click(edit!);
    fireEvent.change(await screen.findByDisplayValue('Wallet'), { target: { value: 'Pocket' } });
    fireEvent.click(screen.getByRole('button', { name: /save|update/i }));
    await waitFor(() => expect(calls.find((c) => c.method === 'PUT')?.body).toMatchObject({ name: 'Pocket', balance: 500, keep_balance: true }));
  });

  it('counts budgets instead of adding up spending that overlaps', async () => {
    const row = (id: string, name: string, amount: number, spent: number) => ({
      budget: { id, name, amount, period: 'monthly' }, status: { spent_amount: spent },
    });
    respond = (_, path) => answer(path.includes('categories') ? [] : [row('a', 'Everything', 1000, 500), row('f', 'Food', 300, 500)]);
    render(<BudgetsPage />);
    expect(await screen.findByText('Everything')).toBeInTheDocument();
    expect(screen.queryByText('Total Spent')).not.toBeInTheDocument();
    expect(screen.getByText('Within budget').nextSibling).toHaveTextContent('1');
    expect(screen.getByText('Over budget').nextSibling).toHaveTextContent('1');
  });
});
