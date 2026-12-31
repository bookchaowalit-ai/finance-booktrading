/**
 * Orders the bot sent without getting an answer and that the exchange does not
 * show. Only the user can tell whether they went through.
 */
'use client';

import { useState } from 'react';
import Button from '@/components/ui/Button';
import { useToast } from '@/components/ui/Toast';
import { authHeaders } from '@/services/auth-headers';

const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL || '';

export interface UnsureOrder {
  symbol: string;
  side: string;
  client_order_id: string;
  exchange: string;
  quantity: number;
  submitted_at: string;
}

export default function UnsureOrders({ orders, onAnswered }: { orders: UnsureOrder[]; onAnswered: () => void }) {
  const { success, error } = useToast();
  const [sending, setSending] = useState<string | null>(null);
  const [parts, setParts] = useState<Record<string, string>>({});

  const partOf = (order: UnsureOrder) => {
    const part = Number(parts[order.client_order_id]);
    return part > 0 && part < order.quantity ? part : null;
  };

  const answer = async (order: UnsureOrder, filled: boolean, part?: number) => {
    const what = `${order.symbol} จำนวน ${order.quantity} (รหัส ${order.client_order_id})`;
    const verb = order.side === 'BUY' ? 'ซื้อ' : 'ขาย';
    const next = order.side === 'BUY'
      ? (filled ? 'บอทจะดูแลเหรียญนี้ต่อ' : 'บอทจะไม่นับเหรียญจำนวนนี้')
      : (filled ? 'บอทจะเลิกดูแลเหรียญจำนวนนี้' : 'บอทจะดูแลต่อ และอาจส่งขายใหม่ทันที');
    const question = part !== undefined
      ? `ยืนยันว่า${verb} ${what} ได้แค่ ${part} และไม่มีคำสั่งนี้ค้างอยู่ในตลาด? บอทจะนับเฉพาะจำนวนนี้ว่า${verb}แล้ว${order.side === 'BUY' ? '' : ' และอาจส่งขายส่วนที่เหลือทันที'}`
      : null;
    if (!window.confirm(question ?? (filled ? `ยืนยันว่า${verb} ${what} ครบแล้ว? ${next}` : `ยืนยันว่ายังไม่ได้${verb} ${what} เลย และไม่มีคำสั่งนี้ค้างอยู่ในตลาด? ${next}`))) return;
    setSending(order.client_order_id);
    try {
      const response = await fetch(`${API_BASE_URL}/api/bot/order-answer`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeaders() },
        body: JSON.stringify({ clientOrderId: order.client_order_id, filled, filledQuantity: part }),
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

  if (orders.length === 0) return null;
  return (
    <div role="alert" className="px-4 py-3 shrink-0 space-y-2 border-b border-red-300 dark:border-red-800 bg-red-50 dark:bg-red-950 text-sm text-red-900 dark:text-red-100">
      <p>
        <strong>บอทไม่รู้ว่าคำสั่งนี้สำเร็จหรือไม่ เหรียญคู่นี้ยังไม่มีตัวตัดขาดทุน</strong>{' '}
        เปิดแอปของตลาดเพื่อเช็กก่อน ถ้าคำสั่งยังค้างอยู่ ให้ยกเลิกในแอปก่อน แล้วค่อยเลือกคำตอบ ถ้าสำเร็จแค่บางส่วน ให้ใส่จำนวนที่สำเร็จตามที่ตลาดแสดง
      </p>
      {orders.map((order) => (
        <div key={order.client_order_id} className="flex flex-wrap items-center gap-2">
          <span className="min-w-0 break-words">
            {order.side === 'BUY' ? 'ซื้อ' : 'ขาย'} {order.symbol} {order.quantity} · {order.exchange || 'ไม่ทราบตลาด'} · {new Date(order.submitted_at).toLocaleString('th-TH')} · รหัส <span className="font-mono break-all">{order.client_order_id}</span>
          </span>
          <Button size="sm" variant="secondary" disabled={sending !== null} onClick={() => answer(order, true)}>{order.side === 'BUY' ? 'ซื้อครบแล้ว' : 'ขายครบแล้ว'}</Button>
          <Button size="sm" variant="secondary" disabled={sending !== null} onClick={() => answer(order, false)}>{order.side === 'BUY' ? 'ไม่ได้ซื้อ และไม่มีคำสั่งค้าง' : 'ไม่ได้ขาย และไม่มีคำสั่งค้าง'}</Button>
          <input
            type="number"
            inputMode="decimal"
            min="0"
            max={order.quantity}
            step="any"
            aria-label={`จำนวนที่สำเร็จของ ${order.client_order_id}`}
            placeholder="จำนวนที่สำเร็จ"
            value={parts[order.client_order_id] ?? ''}
            onChange={(event) => setParts({ ...parts, [order.client_order_id]: event.target.value })}
            className="w-36 rounded border border-red-300 dark:border-red-800 bg-transparent px-2 py-1"
          />
          <Button size="sm" variant="secondary" disabled={sending !== null || partOf(order) === null} onClick={() => answer(order, true, partOf(order) ?? undefined)}>สำเร็จบางส่วน</Button>
        </div>
      ))}
    </div>
  );
}
