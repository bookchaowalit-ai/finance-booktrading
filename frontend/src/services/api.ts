/**
 * API Service - Production Ready
 * Robust API client with retry logic, error handling, and type safety
 */

// Session auth headers are shared with the strategy services
// (monitoring, backtest, airdrop/signal trackers).
import { authHeaders } from './auth-headers';
import { errorMessageFromResponse } from './forbidden';

// ── Types ──────────────────────────────────────────────────────────────────────

export interface ApiError extends Error {
  status: number;
  statusText: string;
  endpoint: string;
  retryAfter?: number;
}

export interface FetchOptions extends RequestInit {
  timeout?: number;
  retries?: number;
  retryDelay?: number;
}

// ── Configuration ──────────────────────────────────────────────────────────────

const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL || '';
const STRATEGY_API_URL = process.env.NEXT_PUBLIC_STRATEGY_URL || '/strategy-api';
const DEFAULT_TIMEOUT = 15000; // 15 seconds
const DEFAULT_RETRIES = 2;
const DEFAULT_RETRY_DELAY = 1000; // 1 second

// ── Core Fetch with Retry & Timeout ───────────────────────────────────────────

async function fetchWithTimeout(url: string, options: FetchOptions = {}): Promise<Response> {
  const { timeout = DEFAULT_TIMEOUT, signal: existingSignal, ...fetchOptions } = options;

  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), timeout);

  // If there's an existing signal, abort our controller if that one aborts
  if (existingSignal) {
    existingSignal.addEventListener('abort', () => controller.abort(), { once: true });
  }

  try {
    // Every call carries the session: one 401 signs the user out (see apiFetch).
    const headers = new Headers(authHeaders());
    new Headers(fetchOptions.headers).forEach((value, name) => headers.set(name, value));
    const response = await fetch(url, { ...fetchOptions, headers, signal: controller.signal });
    return response;
  } finally {
    clearTimeout(timeoutId);
  }
}

function createApiError(response: Response, endpoint: string): ApiError {
  const error = new Error(`API request failed: ${response.status} ${response.statusText}`) as ApiError;
  error.status = response.status;
  error.statusText = response.statusText;
  error.endpoint = endpoint;

  // Check for Retry-After header
  const retryAfter = response.headers.get('Retry-After');
  if (retryAfter) {
    error.retryAfter = parseInt(retryAfter, 10);
  }

  return error;
}

async function apiFetch(
  url: string,
  options: FetchOptions = {}
): Promise<Response> {
  const { retries = DEFAULT_RETRIES, retryDelay = DEFAULT_RETRY_DELAY, ...fetchOptions } = options;

  let lastError: ApiError | Error | null = null;

  for (let attempt = 0; attempt <= retries; attempt++) {
    try {
      const response = await fetchWithTimeout(url, fetchOptions);

      // 401 = unauthorized, clear session and redirect
      if (response.status === 401 && typeof window !== 'undefined') {
        const isOptionalEndpoint = url.includes('/api/indicators') ||
                                   url.includes('/api/health') ||
                                   url.includes('/api/status');

        if (!isOptionalEndpoint) {
          localStorage.removeItem('auth_token');
          localStorage.removeItem('user');
          const locale = window.location.pathname.split('/')[1] || 'th';
          window.location.href = `/${locale}`;
        }
      }

      // 429 = rate limited, wait and retry
      if (response.status === 429 && attempt < retries) {
        const retryAfter = response.headers.get('Retry-After');
        const delay = retryAfter ? parseInt(retryAfter, 10) * 1000 : retryDelay * Math.pow(2, attempt);
        await new Promise(resolve => setTimeout(resolve, delay));
        continue;
      }

      // 5xx = server error, retry with exponential backoff
      if (response.status >= 500 && attempt < retries) {
        const delay = retryDelay * Math.pow(2, attempt);
        await new Promise(resolve => setTimeout(resolve, delay));
        continue;
      }

      return response;
    } catch (err) {
      lastError = err instanceof Error ? err : new Error(String(err));

      // Don't retry on abort or client errors
      if (lastError.name === 'AbortError') {
        throw new Error('Request timeout') as ApiError;
      }

      if (attempt < retries) {
        const delay = retryDelay * Math.pow(2, attempt);
        await new Promise(resolve => setTimeout(resolve, delay));
      }
    }
  }

  throw lastError || new Error('Request failed after retries');
}

/** Stop-loss / take-profit rule for one symbol, in percent (0 = off). */
export interface SLTPRule {
  symbol: string;
  stopLossPercent: number;
  takeProfitPercent: number;
  trailingStop: boolean;
  trailingStopPercent: number;
  enabled: boolean;
}

// ── API Client ─────────────────────────────────────────────────────────────────

export const api = {
  // ── Bot Control ────────────────────────────────────────────────────────────

  async startBot(): Promise<void> {
    const response = await apiFetch(`${API_BASE_URL}/api/bot/start`, {
      method: 'POST',
      headers: authHeaders(),
    });
    if (!response.ok) {
      throw new Error(await errorMessageFromResponse(response, 'Failed to start bot'));
    }
  },

  async stopBot(): Promise<void> {
    const response = await apiFetch(`${API_BASE_URL}/api/bot/stop`, {
      method: 'POST',
      headers: authHeaders(),
    });
    if (!response.ok) {
      throw new Error(await errorMessageFromResponse(response, 'Failed to stop bot'));
    }
  },

  async getBotStatus() {
    try {
      const response = await apiFetch(`${API_BASE_URL}/api/bot/status`, {
        headers: authHeaders(),
      });
      if (!response.ok) return null;
      return response.json();
    } catch {
      return null;
    }
  },

  // ── Portfolio ──────────────────────────────────────────────────────────────

  async getPortfolio() {
    try {
      const response = await apiFetch(`${API_BASE_URL}/api/portfolio`, {
        headers: authHeaders(),
      });
      if (!response.ok) return [];
      const data = await response.json();
      const raw: any[] = data.balances || data || [];
      return raw.map((item) => ({
        symbol: item.symbol ?? '',
        balance: item.balance ?? 0,
        locked: item.locked ?? 0,
        avgBuyPrice: item.avgBuyPrice ?? item.avg_buy_price ?? 0,
        updatedAt: item.updatedAt ?? item.updated_at ?? new Date().toISOString(),
      }));
    } catch {
      return [];
    }
  },

  // ── Orders ─────────────────────────────────────────────────────────────────

  async getOrders() {
    try {
      const response = await apiFetch(`${API_BASE_URL}/api/orders`, {
        headers: authHeaders(),
      });
      if (!response.ok) return [];
      const data = await response.json();
      return data ?? [];
    } catch {
      return [];
    }
  },

  async cancelOrder(orderId: string): Promise<void> {
    const response = await apiFetch(`${API_BASE_URL}/api/orders/${orderId}`, {
      method: 'DELETE',
      headers: authHeaders(),
    });
    if (!response.ok) {
      throw new Error(await errorMessageFromResponse(response, 'Failed to cancel order'));
    }
  },

  // ── Trade History ──────────────────────────────────────────────────────────

  async getTradeHistory(limit = 50) {
    try {
      const response = await apiFetch(`${API_BASE_URL}/api/trades?limit=${limit}`, {
        headers: authHeaders(),
      });
      if (!response.ok) return [];
      const data = await response.json();
      return data ?? [];
    } catch {
      return [];
    }
  },

  async getPerformance() {
    try {
      const response = await apiFetch(`${API_BASE_URL}/api/performance`, {
        headers: authHeaders(),
      });
      if (!response.ok) return { winRate: 0 };
      return response.json();
    } catch {
      return { winRate: 0 };
    }
  },

  // ── Technical Indicators ───────────────────────────────────────────────────

  async getIndicators() {
    try {
      const response = await apiFetch(`${STRATEGY_API_URL}/api/indicators`, { headers: authHeaders() });
      if (!response.ok) return {};
      return response.json();
    } catch {
      return {};
    }
  },

  // ── Exchange & Balances ────────────────────────────────────────────────────

  async getExchangeBalances(): Promise<Array<{ currency: string; free: number; locked: number; total: number }>> {
    try {
      const response = await apiFetch(`${API_BASE_URL}/api/exchange/balances`, {
        headers: authHeaders(),
      });
      if (!response.ok) return [];
      const data = await response.json();
      return (data.balances || []) as Array<{ currency: string; free: number; locked: number; total: number }>;
    } catch {
      return [];
    }
  },

  async getAllBalances() {
    try {
      const response = await apiFetch(`${API_BASE_URL}/api/exchange/all-balances`, {
        headers: authHeaders(),
      });
      if (!response.ok) {
        return { exchanges: {}, totalTHB: 0, totalUSDT: 0, exchangeCount: 0, cached: false, timestamp: '' };
      }
      return response.json();
    } catch {
      return { exchanges: {}, totalTHB: 0, totalUSDT: 0, exchangeCount: 0, cached: false, timestamp: '' };
    }
  },

  async refreshAllBalances() {
    const response = await apiFetch(`${API_BASE_URL}/api/exchange/balances`, {
      method: 'POST',
      headers: authHeaders(),
    });
    if (!response.ok) {
      throw new Error(await errorMessageFromResponse(response, 'Failed to refresh balances'));
    }
    return response.json();
  },

  // ── Settings ───────────────────────────────────────────────────────────────

  async exportConfig() {
    const response = await apiFetch(`${API_BASE_URL}/api/settings/export`, {
      method: 'POST',
      headers: authHeaders(),
    });
    if (!response.ok) {
      throw new Error(await errorMessageFromResponse(response, 'Failed to export configuration'));
    }
    return response.json();
  },

  async importConfig(config: any): Promise<void> {
    const response = await apiFetch(`${API_BASE_URL}/api/settings/import`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify(config),
    });
    if (!response.ok) {
      throw new Error(await errorMessageFromResponse(response, 'Failed to import configuration'));
    }
  },

  // ── Notifications ──────────────────────────────────────────────────────────

  async getNotifications() {
    try {
      const response = await apiFetch(`${API_BASE_URL}/api/notifications`, {
        headers: authHeaders(),
      });
      if (!response.ok) return [];
      return response.json();
    } catch {
      return [];
    }
  },

  async markNotificationRead(id: string): Promise<void> {
    const response = await apiFetch(`${API_BASE_URL}/api/notifications/${id}/read`, {
      method: 'POST',
      headers: authHeaders(),
    });
    if (!response.ok) {
      throw new Error('Failed to mark notification as read');
    }
  },

  async markAllNotificationsRead(): Promise<void> {
    const response = await apiFetch(`${API_BASE_URL}/api/notifications/read-all`, {
      method: 'POST',
      headers: authHeaders(),
    });
    // Don't throw on error - this is a best-effort operation
  },

  async deleteNotification(id: string): Promise<void> {
    const response = await apiFetch(`${API_BASE_URL}/api/notifications/${id}`, {
      method: 'DELETE',
      headers: authHeaders(),
    });
    // Don't throw on error - this is a best-effort operation
  },

  async clearAllNotifications(): Promise<void> {
    const response = await apiFetch(`${API_BASE_URL}/api/notifications/clear-all`, {
      method: 'POST',
      headers: authHeaders(),
    });
    // Don't throw on error - this is a best-effort operation
  },

  // ── Strategy ───────────────────────────────────────────────────────────────

  async getStrategyConfig() {
    try {
      const response = await apiFetch(`${STRATEGY_API_URL}/api/strategy/config`, {
        headers: authHeaders(),
      });
      if (!response.ok) return null;
      return response.json();
    } catch {
      return null;
    }
  },

  // ── Stop Loss / Take Profit ────────────────────────────────────────────────

  /** The saved exit rule of the signed-in user. Throws when it cannot be read: "off" must never be a guess. */
  async getSLTP(symbol: string): Promise<SLTPRule> {
    const response = await apiFetch(`${API_BASE_URL}/api/sltp/${encodeURIComponent(symbol)}`, {
      headers: authHeaders(),
    });
    if (!response.ok) {
      throw new Error('Failed to load SL/TP');
    }
    return response.json();
  },

  async setSLTP(rule: SLTPRule): Promise<void> {
    const response = await apiFetch(`${API_BASE_URL}/api/sltp`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify(rule),
    });
    if (!response.ok) {
      throw new Error('Failed to set SL/TP');
    }
  },

  // ── Journal ────────────────────────────────────────────────────────────────

  async getJournalEntries(): Promise<any[]> {
    try {
      const response = await apiFetch(`${API_BASE_URL}/api/journal`, {
        headers: authHeaders(),
      });
      if (!response.ok) return [];
      return response.json();
    } catch {
      return [];
    }
  },

  async createJournalEntry(entry: any): Promise<any> {
    const response = await apiFetch(`${API_BASE_URL}/api/journal`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify(entry),
    });
    if (!response.ok) throw new Error('Failed to create journal entry');
    return response.json();
  },

  async deleteJournalEntry(id: string): Promise<void> {
    const response = await apiFetch(`${API_BASE_URL}/api/journal/${id}`, {
      method: 'DELETE',
      headers: authHeaders(),
    });
    // Don't throw on error - this is a best-effort operation
  },

  async updateJournalEntry(id: string, entry: any): Promise<void> {
    const response = await apiFetch(`${API_BASE_URL}/api/journal/${id}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify(entry),
    });
    // Don't throw on error - this is a best-effort operation
  },

  // ── Real Grid Trading ───────────────────────────────────────────────────────

  async getRealGridStatus() {
    try {
      const response = await apiFetch(`${STRATEGY_API_URL}/api/real-grid/status`, {
        headers: authHeaders(),
      });
      if (!response.ok) return null;
      return response.json();
    } catch {
      return null;
    }
  },

  async killRealGrid(): Promise<void> {
    const response = await apiFetch(`${STRATEGY_API_URL}/api/real-grid/kill`, {
      method: 'POST',
      headers: authHeaders(),
    });
    if (!response.ok) {
      throw new Error(await errorMessageFromResponse(response, 'Failed to kill grid bot'));
    }
  },

  async enableRealGrid(): Promise<void> {
    const response = await apiFetch(`${STRATEGY_API_URL}/api/real-grid/enable`, {
      method: 'POST',
      headers: authHeaders(),
    });
    if (!response.ok) {
      throw new Error(await errorMessageFromResponse(response, 'Failed to enable grid bot'));
    }
  },

  async getRealGridConfig(symbol: string) {
    try {
      const response = await apiFetch(`${STRATEGY_API_URL}/api/real-grid/config/${symbol}`, {
        headers: authHeaders(),
      });
      if (!response.ok) return null;
      return response.json();
    } catch {
      return null;
    }
  },

  async updateRealGridConfig(symbol: string, config: Record<string, unknown>): Promise<void> {
    const response = await apiFetch(`${STRATEGY_API_URL}/api/real-grid/config/${symbol}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify(config),
    });
    if (!response.ok) {
      throw new Error(await errorMessageFromResponse(response, 'Failed to update config'));
    }
  },

  async getRealGridHealth() {
    try {
      const response = await apiFetch(`${STRATEGY_API_URL}/api/real-grid/health`, {
        headers: authHeaders(),
      });
      if (!response.ok) return null;
      return response.json();
    } catch {
      return null;
    }
  },

  async restartRealGrid(): Promise<void> {
    const response = await apiFetch(`${STRATEGY_API_URL}/api/real-grid/restart`, {
      method: 'POST',
      headers: authHeaders(),
    });
    if (!response.ok) {
      throw new Error(await errorMessageFromResponse(response, 'Failed to restart bot'));
    }
  },

  async getRealGridPerformance() {
    try {
      const response = await apiFetch(`${STRATEGY_API_URL}/api/real-grid/performance`, {
        headers: authHeaders(),
      });
      if (!response.ok) return null;
      return response.json();
    } catch {
      return null;
    }
  },

  async getDailyReport(symbol: string = 'BTCTHB') {
    try {
      const response = await apiFetch(`${STRATEGY_API_URL}/api/report/daily?symbol=${symbol}`, {
        headers: authHeaders(),
      });
      if (!response.ok) return null;
      return response.json();
    } catch {
      return null;
    }
  },

  // ── Paper Grid Bot (Geometric + DGT + Confluence) ─────────────────────────────

  async getPaperGridStatus() {
    try {
      const response = await apiFetch(`${STRATEGY_API_URL}/api/grid/status`, {
        headers: authHeaders(),
      });
      if (!response.ok) return null;
      return response.json();
    } catch {
      return null;
    }
  },

  // ── Polymarket Paper Trading ──────────────────────────────────────────────────

  async getPolyPaperStatus() {
    try {
      const response = await apiFetch(`${STRATEGY_API_URL}/api/poly-paper/status`, {
        headers: authHeaders(),
      });
      if (!response.ok) return null;
      return response.json();
    } catch {
      return null;
    }
  },

  async getPolyPaperPositions(activeOnly: boolean = false) {
    try {
      const response = await apiFetch(`${STRATEGY_API_URL}/api/poly-paper/positions?active_only=${activeOnly}`, {
        headers: authHeaders(),
      });
      if (!response.ok) return [];
      return response.json();
    } catch {
      return [];
    }
  },

  async getPolyPaperTrades(limit: number = 50) {
    try {
      const response = await apiFetch(`${STRATEGY_API_URL}/api/poly-paper/trades?limit=${limit}`, {
        headers: authHeaders(),
      });
      if (!response.ok) return [];
      return response.json();
    } catch {
      return [];
    }
  },

  async getPolyPaperPerformance() {
    try {
      const response = await apiFetch(`${STRATEGY_API_URL}/api/poly-paper/performance`, {
        headers: authHeaders(),
      });
      if (!response.ok) return null;
      return response.json();
    } catch {
      return null;
    }
  },

  async getPolyPaperNotifications(limit: number = 20) {
    try {
      const response = await apiFetch(`${STRATEGY_API_URL}/api/poly-paper/notifications?limit=${limit}`, {
        headers: authHeaders(),
      });
      if (!response.ok) return [];
      return response.json();
    } catch {
      return [];
    }
  },

  async getPolyPaperSignals(limit: number = 30) {
    try {
      const response = await apiFetch(`${STRATEGY_API_URL}/api/poly-paper/signals?limit=${limit}`, {
        headers: authHeaders(),
      });
      if (!response.ok) return [];
      return response.json();
    } catch {
      return [];
    }
  },

  // ── Arbitrage Paper Trading ──────────────────────────────────────────────────

  async getArbPaperStatus() {
    try {
      const response = await apiFetch(`${STRATEGY_API_URL}/api/arb-paper/status`, {
        headers: authHeaders(),
      });
      if (!response.ok) return null;
      return response.json();
    } catch {
      return null;
    }
  },

  async resetArbPaper() {
    try {
      const response = await apiFetch(`${STRATEGY_API_URL}/api/arb-paper/reset`, {
        method: 'POST',
        headers: authHeaders(),
      });
      return response.ok;
    } catch {
      return false;
    }
  },

  async resetPolyKillSwitch() {
    try {
      const response = await apiFetch(`${STRATEGY_API_URL}/api/poly-paper/reset-kill-switch`, {
        method: 'POST',
        headers: authHeaders(),
      });
      return response.ok;
    } catch {
      return false;
    }
  },

  async getTradeStatus() {
    try {
      const response = await apiFetch(`${API_BASE_URL}/api/trade/status`, {
        headers: authHeaders(),
      });
      if (!response.ok) return null;
      return response.json();
    } catch {
      return null;
    }
  },

  async getTradeBalances(): Promise<Array<{ asset: string; free: number; locked: number; total: number }>> {
    try {
      const response = await apiFetch(`${API_BASE_URL}/api/trade/balances`, {
        headers: authHeaders(),
      });
      if (!response.ok) return [];
      const data = await response.json();
      return data.balances || [];
    } catch {
      return [];
    }
  },

  async getTradeTicker(symbol: string) {
    try {
      const response = await apiFetch(`${API_BASE_URL}/api/trade/ticker?symbol=${symbol}`, {
        headers: authHeaders(),
      });
      if (!response.ok) return null;
      return response.json();
    } catch {
      return null;
    }
  },

  async getTradeOpenOrders(symbol: string = 'BTCTHB') {
    try {
      const response = await apiFetch(`${API_BASE_URL}/api/trade/open-orders?symbol=${symbol}`, {
        headers: authHeaders(),
      });
      if (!response.ok) return { symbol, orders: [] };
      return response.json();
    } catch {
      return { symbol, orders: [] };
    }
  },

  async getRealTradeHistory(limit: number = 50) {
    try {
      const response = await apiFetch(`${API_BASE_URL}/api/trade/history?limit=${limit}`, {
        headers: authHeaders(),
      });
      if (!response.ok) return [];
      const data = await response.json();
      return data ?? [];
    } catch {
      return [];
    }
  },

  async cancelTradeOrder(symbol: string, orderId: number): Promise<void> {
    const response = await apiFetch(`${API_BASE_URL}/api/trade/cancel-order`, {
      method: 'POST',
      headers: authHeaders(),
      body: JSON.stringify({ symbol, orderId }),
    });
    if (!response.ok) {
      throw new Error(await errorMessageFromResponse(response, 'Failed to cancel order'));
    }
  },

  // ── Risk Manager ────────────────────────────────────────────────────────────

  async getRiskStatus() {
    try {
      const response = await apiFetch(`${STRATEGY_API_URL}/api/risk/status`, {
        headers: authHeaders(),
      });
      if (!response.ok) return null;
      return response.json();
    } catch {
      return null;
    }
  },

  async resetRisk(): Promise<void> {
    const response = await apiFetch(`${STRATEGY_API_URL}/api/risk/reset`, {
      method: 'POST',
      headers: authHeaders(),
    });
    if (!response.ok) {
      throw new Error(await errorMessageFromResponse(response, 'Failed to reset risk'));
    }
  },

  // ── Trade Journal ─────────────────────────────────────────────────────────

  async getTradeJournalEntries(limit: number = 50, status?: string) {
    try {
      const params = new URLSearchParams({ limit: String(limit) });
      if (status) params.set('status', status);
      const response = await apiFetch(`${API_BASE_URL}/api/journal/list?${params}`, {
        headers: authHeaders(),
      });
      if (!response.ok) return [];
      return response.json();
    } catch {
      return [];
    }
  },

  async getJournalStats() {
    try {
      const response = await apiFetch(`${API_BASE_URL}/api/journal/stats`, {
        headers: authHeaders(),
      });
      if (!response.ok) return null;
      return response.json();
    } catch {
      return null;
    }
  },

  // ── Evidence ──────────────────────────────────────────────────────────────

  async getEvidence() {
    try {
      const response = await apiFetch(`${STRATEGY_API_URL}/api/evidence`, {
        headers: authHeaders(),
      });
      if (!response.ok) return null;
      return response.json();
    } catch {
      return null;
    }
  },

  async getResearch() {
    try {
      const response = await apiFetch(`${STRATEGY_API_URL}/api/research`, {
        headers: authHeaders(),
      });
      if (!response.ok) return null;
      return response.json();
    } catch {
      return null;
    }
  },

  async getCommandCenter() {
    try {
      const response = await apiFetch(`${STRATEGY_API_URL}/api/command-center`, {
        headers: authHeaders(),
      });
      if (!response.ok) return null;
      return response.json();
    } catch {
      return null;
    }
  },

  // ── Paper Trading Engine (Go — BTCTHB) ──────────────────────────────────────

  async getPaperPortfolio() {
    try {
      const response = await apiFetch(`${API_BASE_URL}/api/paper/portfolio`);
      if (!response.ok) return null;
      return response.json();
    } catch {
      return null;
    }
  },

  async getPaperOpenOrders() {
    try {
      const response = await apiFetch(`${API_BASE_URL}/api/paper/orders`);
      if (!response.ok) return [];
      return response.json();
    } catch {
      return [];
    }
  },

  async getPaperHistory() {
    try {
      const response = await apiFetch(`${API_BASE_URL}/api/paper/history`);
      if (!response.ok) return [];
      return response.json();
    } catch {
      return [];
    }
  },

  async getPaperSnapshots(limit = 200) {
    try {
      const response = await apiFetch(`${API_BASE_URL}/api/paper/snapshots?limit=${limit}`);
      if (!response.ok) return [];
      return response.json();
    } catch {
      return [];
    }
  },

  async getPriceAlerts() {
    try {
      const response = await apiFetch(`${API_BASE_URL}/api/price-alerts`);
      if (!response.ok) return [];
      return response.json();
    } catch {
      return [];
    }
  },

  async createPriceAlert(symbol: string, targetPrice: number, direction: 'ABOVE' | 'BELOW') {
    try {
      const response = await fetch(`${API_BASE_URL}/api/price-alerts`, {
        method: 'POST',
        headers: authHeaders(),
        body: JSON.stringify({ symbol, target_price: targetPrice, direction }),
      });
      if (!response.ok) return null;
      return response.json();
    } catch {
      return null;
    }
  },

  async deletePriceAlert(id: string) {
    try {
      const response = await fetch(`${API_BASE_URL}/api/price-alerts`, {
        method: 'DELETE',
        headers: authHeaders(),
        body: JSON.stringify({ id }),
      });
      return response.ok;
    } catch {
      return false;
    }
  },

  async resetPriceAlerts() {
    try {
      const response = await fetch(`${API_BASE_URL}/api/price-alerts/reset`, {
        method: 'POST',
        headers: authHeaders(),
      });
      return response.ok;
    } catch {
      return false;
    }
  },
};

export default api;
