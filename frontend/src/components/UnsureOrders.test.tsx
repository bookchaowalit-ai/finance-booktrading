import { afterEach, beforeEach, describe, expect, it, vi, type Mock } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import React from 'react';
import UnsureOrders from '@/components/UnsureOrders';

const toast = { success: vi.fn(), error: vi.fn() };
vi.mock('@/components/ui/Toast', () => ({ useToast: () => toast }));

const sale = { symbol: 'BTCTHB', side: 'SELL', client_order_id: 's-1', exchange: 'binance_th', quantity: 0.5, submitted_at: '2026-12-31T00:00:00Z' };

describe('UnsureOrders', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    global.fetch = vi.fn(async () => ({ ok: true, status: 200 })) as unknown as typeof fetch;
  });
  afterEach(cleanup);

  it('shows nothing without a question', () => {
    const { container } = render(<UnsureOrders orders={[]} onAnswered={() => {}} />);
    expect(container.innerHTML).toBe('');
  });

  it.each([['ขายครบแล้ว', 'SELL', true], ['ไม่ได้ขาย และไม่มีคำสั่งค้าง', 'SELL', false], ['ซื้อครบแล้ว', 'BUY', true], ['ไม่ได้ซื้อ และไม่มีคำสั่งค้าง', 'BUY', false]])('sends "%s" after a confirmation', async (name, side, filled) => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValue(true);
    const onAnswered = vi.fn();
    render(<UnsureOrders orders={[{ ...sale, side }]} onAnswered={onAnswered} />);
    fireEvent.click(screen.getByRole('button', { name }));
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(confirm.mock.calls[0][0]).toContain('s-1');
    expect(screen.getByRole('alert').textContent).toContain('s-1');
    if (!filled) expect(confirm.mock.calls[0][0]).toContain('ไม่มีคำสั่งนี้ค้างอยู่');
    expect(global.fetch).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name }));
    await waitFor(() => expect(onAnswered).toHaveBeenCalled());
    const [url, options] = (global.fetch as unknown as Mock).mock.calls[0];
    expect(url).toMatch(/\/api\/bot\/order-answer$/);
    expect(JSON.parse(options.body)).toEqual({ clientOrderId: 's-1', filled });
    expect(toast.success).toHaveBeenCalled();
  });

  it('sends the part that went through, and only one that can be', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    render(<UnsureOrders orders={[sale]} onAnswered={() => {}} />);
    const button = screen.getByRole('button', { name: 'สำเร็จบางส่วน' }) as HTMLButtonElement;
    const amount = screen.getByLabelText('จำนวนที่สำเร็จของ s-1');
    for (const value of ['', '0', '0.5', '2']) {
      fireEvent.change(amount, { target: { value } });
      expect(button.disabled).toBe(true);
    }
    fireEvent.change(amount, { target: { value: '0.2' } });
    fireEvent.click(button);
    await waitFor(() => expect(global.fetch).toHaveBeenCalled());
    const [, options] = (global.fetch as unknown as Mock).mock.calls[0];
    expect(JSON.parse(options.body)).toEqual({ clientOrderId: 's-1', filled: true, filledQuantity: 0.2 });
  });
});
