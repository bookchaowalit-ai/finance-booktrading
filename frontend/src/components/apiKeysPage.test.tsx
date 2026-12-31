import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import APIKeysPage from '@/app/[lang]/dashboard/settings/api-keys/page';
import { ToastProvider } from '@/components/ui/Toast';

const calls: Array<{ method: string; path: string; body: Record<string, unknown> }> = [];
const stored = [
  { id: 'binance_th', exchange: 'binance_th', apiKey: 'main****', apiSecret: '****', testnet: false, isActive: true, createdAt: '2026-12-31T00:00:00Z' },
  { id: 'strategy:binance_th', exchange: 'binance_th', account: 'strategy', apiKey: 'stra****', apiSecret: '****', testnet: false, isActive: true, createdAt: '2026-12-31T00:00:00Z' },
];

beforeEach(() => {
  calls.length = 0;
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method) calls.push({ method: init.method, path: url.split('/').pop()!, body: JSON.parse(String(init.body)) });
    return new Response(JSON.stringify(init?.method ? { status: 'success' } : { keys: stored }), { status: 200 });
  }));
});
afterEach(() => vi.unstubAllGlobals());

const show = () => render(<ToastProvider><APIKeysPage /></ToastProvider>);

it('saves keys for the strategy bots apart from the main ones', async () => {
  show();
  await screen.findByText('Grid, DCA, trend');
  fireEvent.change(screen.getByLabelText('Used by'), { target: { value: 'strategy' } });
  expect(screen.getByRole('note').textContent).toMatch(/separate account/);
  fireEvent.change(screen.getByPlaceholderText('Enter API key'), { target: { value: 'dummy-value-1' } });
  fireEvent.change(screen.getByPlaceholderText('Enter API secret'), { target: { value: 'dummy-value-2' } });
  fireEvent.submit(screen.getByPlaceholderText('Enter API key').closest('form')!);
  await waitFor(() => expect(calls).toHaveLength(1));
  expect(calls[0]).toMatchObject({ path: 'strategy-account', body: { provider: 'binance_th', coins_moved: false, orders_closed: false } });
});

it('deletes only the keys of the strategy bots, after a warning', async () => {
  show();
  await screen.findByText('Grid, DCA, trend');
  fireEvent.click(screen.getAllByLabelText('Delete API key')[1]);
  expect(screen.getByRole('alert').textContent).toMatch(/Stop them first/);
  fireEvent.click(screen.getByLabelText(/I moved the coins/));
  fireEvent.click(screen.getByLabelText('Confirm delete'));
  await waitFor(() => expect(calls).toEqual([
    { method: 'DELETE', path: 'strategy-account', body: { provider: 'binance_th', coins_moved: true, coins_sold: false, orders_closed: false } },
  ]));
});

it('asks about open orders before main keys are replaced or deleted', async () => {
  show();
  await screen.findByText('Grid, DCA, trend');
  expect(screen.queryByLabelText(/no order of the bots is open/)).toBeNull(); // no Bitkub keys yet
  fireEvent.change(screen.getByLabelText('Exchange'), { target: { value: 'binance_th' } });
  fireEvent.click(screen.getByLabelText(/no order of the bots is open/));
  fireEvent.change(screen.getByPlaceholderText('Enter API key'), { target: { value: 'dummy-value-1' } });
  fireEvent.change(screen.getByPlaceholderText('Enter API secret'), { target: { value: 'dummy-value-2' } });
  fireEvent.submit(screen.getByPlaceholderText('Enter API key').closest('form')!);
  await waitFor(() => expect(calls).toHaveLength(1));
  expect(calls[0]).toMatchObject({ path: 'configure', body: { provider: 'binance_th', orders_closed: true } });

  fireEvent.click(screen.getAllByLabelText('Delete API key')[0]);
  expect((screen.getByLabelText(/no order of the bots is open/) as HTMLInputElement).checked).toBe(false);
  fireEvent.click(screen.getByLabelText('Confirm delete'));
  await waitFor(() => expect(calls).toHaveLength(2));
  expect(calls[1]).toEqual({ method: 'DELETE', path: 'configure', body: { provider: 'binance_th', orders_closed: false } });
});

it('asks about open orders once the server refused to replace keys that are not in the list', async () => {
  show();
  await screen.findByText('Grid, DCA, trend');
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ error: 'nothing changed' }), { status: 409 })));
  expect(screen.queryByLabelText(/no order of the bots is open/)).toBeNull();
  fireEvent.change(screen.getByPlaceholderText('Enter API key'), { target: { value: 'dummy-value-1' } });
  fireEvent.change(screen.getByPlaceholderText('Enter API secret'), { target: { value: 'dummy-value-2' } });
  fireEvent.submit(screen.getByPlaceholderText('Enter API key').closest('form')!);
  expect(await screen.findByLabelText(/no order of the bots is open/)).toBeTruthy();
});
