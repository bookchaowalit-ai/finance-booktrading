/**
 * Sales the bot sent without getting an answer and that the exchange does not
 * show. Only the user can tell whether they went through.
 */
'use client';

import { useState } from 'react';
import Button from '@/components/ui/Button';
import { useToast } from '@/components/ui/Toast';
import { authHeaders } from '@/services/auth-headers';

const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL || '';

export interface UnsureSale {
  symbol: string;
  client_order_id: string;
  exchange: string;
  quantity: number;
  submitted_at: string;
}

export default function UnsureSales({ sales, onAnswered }: { sales: UnsureSale[]; onAnswered: () => void }) {
  const { success, error } = useToast();
  const [sending, setSending] = useState<string | null>(null);

  const answer = async (sale: UnsureSale, sold: boolean) => {
    const what = `${sale.symbol} จำนวน ${sale.quantity}`;
    if (!window.confirm(sold
      ? `ยืนยันว่าขาย ${what} ครบแล้ว? บอทจะเลิกดูแลเหรียญจำนวนนี้`
      : `ยืนยันว่า ${what} ยังไม่ได้ขายเลย? บอทจะดูแลต่อ และอาจส่งขายใหม่ทันที`)) return;
    setSending(sale.client_order_id);
    try {
      const response = await fetch(`${API_BASE_URL}/api/bot/sale-answer`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeaders() },
        body: JSON.stringify({ clientOrderId: sale.client_order_id, sold }),
      });
      if (response.ok) success('บันทึกคำตอบแล้ว บอทจะทำต่อ');
      else error('บันทึกคำตอบไม่สำเร็จ ลองโหลดหน้าใหม่แล้วตอบอีกครั้ง');
    } catch {
      error('ติดต่อเซิร์ฟเวอร์ไม่ได้ ลองอีกครั้ง');
    } finally {
      setSending(null);
      onAnswered();
    }
  };

  if (sales.length === 0) return null;
  return (
    <div role="alert" className="px-4 py-3 shrink-0 space-y-2 border-b border-red-300 dark:border-red-800 bg-red-50 dark:bg-red-950 text-sm text-red-900 dark:text-red-100">
      <p>
        <strong>บอทไม่รู้ว่าคำสั่งขายนี้สำเร็จหรือไม่ เหรียญเหล่านี้ยังไม่มีตัวตัดขาดทุน</strong>{' '}
        เปิดแอปของตลาดเพื่อเช็กก่อน แล้วเลือกคำตอบ ถ้าขายไปแค่บางส่วน ให้หยุดบอทและดูแลเหรียญที่เหลือเอง
      </p>
      {sales.map((sale) => (
        <div key={sale.client_order_id} className="flex flex-wrap items-center gap-2">
          <span className="min-w-0 break-words">
            {sale.symbol} {sale.quantity} · {sale.exchange || 'ไม่ทราบตลาด'} · {new Date(sale.submitted_at).toLocaleString('th-TH')}
          </span>
          <Button size="sm" variant="secondary" disabled={sending !== null} onClick={() => answer(sale, true)}>ขายครบแล้ว</Button>
          <Button size="sm" variant="secondary" disabled={sending !== null} onClick={() => answer(sale, false)}>ยังไม่ได้ขาย</Button>
        </div>
      ))}
    </div>
  );
}
