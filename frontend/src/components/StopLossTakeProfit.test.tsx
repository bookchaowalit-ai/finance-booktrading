import { afterEach, beforeEach, describe, expect, it, vi, type Mock } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import React from 'react';
import StopLossTakeProfit from '@/components/StopLossTakeProfit';

const toast = { success: vi.fn(), error: vi.fn() };
vi.mock('@/components/ui/Toast', () => ({ useToast: () => toast }));

const off = {
  symbol: 'BTCTHB', stopLossPercent: 0, takeProfitPercent: 0, trailingStop: false, trailingStopPercent: 0, enabled: false,
};
const reply = (body: unknown, status = 200) => ({ ok: status < 400, status, headers: new Headers(), json: async () => body });

/** Answers GET with `saved` and records what is POSTed. */
function backend(saved: unknown, status = 200, postStatus = 200) {
  global.fetch = vi.fn(async (_url: string, init?: RequestInit) =>
    init?.method === 'POST' ? reply({}, postStatus) : reply(saved, status)) as unknown as typeof fetch;
}
const calls = (method: string) => (global.fetch as unknown as Mock).mock.calls.filter(([, o]) => (o?.method ?? 'GET') === method);

describe('StopLossTakeProfit', () => {
  beforeEach(() => vi.clearAllMocks());
  afterEach(cleanup);

  it('shows the saved rule and saves changes to the route the backend has', async () => {
    backend({ ...off, stopLossPercent: 4, enabled: true });
    render(<StopLossTakeProfit symbol="BTCTHB" botMode="GRID" />);
    const input = await screen.findByDisplayValue('4');
    expect(calls('GET')[0][0]).toMatch(/\/api\/sltp\/BTCTHB$/);

    fireEvent.change(input, { target: { value: '6' } });
    fireEvent.click(screen.getByRole('button', { name: /save risk management/i }));
    await waitFor(() => expect(toast.success).toHaveBeenCalled());
    const [url, options] = calls('POST')[0];
    expect(url).toMatch(/\/api\/sltp$/);
    expect(JSON.parse(options.body)).toEqual({ ...off, stopLossPercent: 6, enabled: true });
  });

  it('keeps a trailing stop on when it is the only rule', async () => {
    backend({ ...off, trailingStop: true, trailingStopPercent: 3, enabled: true });
    render(<StopLossTakeProfit symbol="BTCTHB" />);
    await screen.findByDisplayValue('3');
    fireEvent.click(screen.getByRole('button', { name: /save risk management/i }));
    await waitFor(() => expect(calls('POST')).toHaveLength(1));
    expect(JSON.parse(calls('POST')[0][1].body)).toMatchObject({ trailingStop: true, trailingStopPercent: 3, enabled: true });
  });

  it('cannot save before the saved rule is on screen', async () => {
    backend({ ...off, stopLossPercent: 4, enabled: true });
    const { rerender } = render(<StopLossTakeProfit symbol="BTCTHB" />);
    const save = () => screen.getByRole<HTMLButtonElement>('button', { name: /save risk management/i });
    expect(save().disabled).toBe(true);
    await screen.findByDisplayValue('4');
    expect(save().disabled).toBe(false);
    rerender(<StopLossTakeProfit symbol="ETHTHB" />);
    expect(save().disabled).toBe(true);
    await waitFor(() => expect(save().disabled).toBe(false));
  });

  it('does not save an empty stop-loss as "off"', async () => {
    backend({ ...off, stopLossPercent: 4, enabled: true });
    render(<StopLossTakeProfit symbol="BTCTHB" />);
    fireEvent.change(await screen.findByDisplayValue('4'), { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: /save risk management/i }));
    expect(toast.error).toHaveBeenCalled();
    expect(calls('POST')).toHaveLength(0);
  });

  it('cannot overwrite a saved rule it could not load', async () => {
    backend({}, 403);
    render(<StopLossTakeProfit symbol="BTCTHB" />);
    expect(await screen.findByRole('alert')).toBeTruthy();
    expect(screen.getByRole<HTMLButtonElement>('button', { name: /save risk management/i }).disabled).toBe(true);
  });

  it('says so when a save fails', async () => {
    backend({ ...off, stopLossPercent: 4, enabled: true }, 200, 403);
    render(<StopLossTakeProfit symbol="BTCTHB" />);
    await screen.findByDisplayValue('4');
    fireEvent.click(screen.getByRole('button', { name: /save risk management/i }));
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(toast.success).not.toHaveBeenCalled();
  });

  it('warns that signal mode does not use it', async () => {
    backend(off);
    render(<StopLossTakeProfit symbol="BTCTHB" botMode="SIGNAL" />);
    expect((await screen.findByRole('status')).textContent).toMatch(/signal mode/i);
  });
});
