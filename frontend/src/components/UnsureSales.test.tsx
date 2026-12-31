import { afterEach, beforeEach, describe, expect, it, vi, type Mock } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import React from 'react';
import UnsureSales from '@/components/UnsureSales';

const toast = { success: vi.fn(), error: vi.fn() };
vi.mock('@/components/ui/Toast', () => ({ useToast: () => toast }));

const sale = { symbol: 'BTCTHB', client_order_id: 's-1', exchange: 'binance_th', quantity: 0.5, submitted_at: '2026-12-31T00:00:00Z' };

describe('UnsureSales', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    global.fetch = vi.fn(async () => ({ ok: true, status: 200 })) as unknown as typeof fetch;
  });
  afterEach(cleanup);

  it('shows nothing without a question', () => {
    const { container } = render(<UnsureSales sales={[]} onAnswered={() => {}} />);
    expect(container.innerHTML).toBe('');
  });

  it.each([['ขายครบแล้ว', true], ['ยังไม่ได้ขาย', false]])('sends "%s" after a confirmation', async (name, sold) => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValue(true);
    const onAnswered = vi.fn();
    render(<UnsureSales sales={[sale]} onAnswered={onAnswered} />);
    fireEvent.click(screen.getByRole('button', { name }));
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(global.fetch).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name }));
    await waitFor(() => expect(onAnswered).toHaveBeenCalled());
    const [url, options] = (global.fetch as unknown as Mock).mock.calls[0];
    expect(url).toMatch(/\/api\/bot\/sale-answer$/);
    expect(JSON.parse(options.body)).toEqual({ clientOrderId: 's-1', sold });
    expect(toast.success).toHaveBeenCalled();
  });
});
