/**
 * API Keys Management Page - Frontend Only Version
 * Stores API keys encrypted in localStorage
 */
'use client';

import { useState, useEffect } from 'react';
import { motion } from 'framer-motion';
import Card from '@/components/ui/Card';
import Button from '@/components/ui/Button';
import { useToast } from '@/components/ui/Toast';
import { EXCHANGE_PROVIDERS } from '@/config/trading-pairs';
import { Key, Shield, CheckCircle, XCircle, Trash2, ExternalLink, Zap, Eye, EyeOff } from 'lucide-react';

interface StoredAPIKey {
  id: string;
  exchange: string;
  /** 'strategy': keys only the grid, DCA and trend bots use. */
  account?: string;
  apiKey: string;
  apiSecret: string;
  passphrase?: string;
  testnet: boolean;
  isActive: boolean;
  createdAt: string;
  lastUsedAt?: string;
}

// What the owner confirms about the strategy bots, for one change of their keys.
const NOTHING_CHECKED = { coins_moved: false, coins_sold: false, orders_closed: false };

export default function APIKeysPage() {
  const { success, error, info } = useToast();
  const [apiKeys, setApiKeys] = useState<StoredAPIKey[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [authError, setAuthError] = useState(false);
  const [selectedExchange, setSelectedExchange] = useState('bitkub');
  const [refusedFor, setRefusedFor] = useState(''); // exchange whose main keys the server did not replace
  const [selectedAccount, setSelectedAccount] = useState('');
  const [checked, setChecked] = useState(NOTHING_CHECKED);
  const [formData, setFormData] = useState({
    apiKey: '',
    apiSecret: '',
    passphrase: '',
    testnet: false,
  });
  const [showSecret, setShowSecret] = useState(false);
  const [isTesting, setIsTesting] = useState<string | null>(null);
  const [deleteConfirmId, setDeleteConfirmId] = useState<string | null>(null);
  const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL || '';

  const getAuthHeaders = (withContentType = false): Record<string, string> => {
    const token = typeof window !== 'undefined' ? localStorage.getItem('auth_token') : null;
    const headers: Record<string, string> = {};
    if (withContentType) headers['Content-Type'] = 'application/json';
    if (token) headers['Authorization'] = `Bearer ${token}`;
    return headers;
  };

  useEffect(() => {
    loadAPIKeys();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Load API keys from backend
  const loadAPIKeys = async () => {
    try {
      const response = await fetch(`${API_BASE_URL}/api/exchange/configure`, {
        headers: getAuthHeaders(),
      });
      if (response.status === 401) {
        setAuthError(true);
      } else if (response.ok) {
        const data = await response.json().catch(() => null);
        if (data && Array.isArray(data.keys)) {
          setApiKeys(data.keys);
        }
      }
    } catch {
      // backend unavailable — show empty list
    } finally {
      setIsLoading(false);
    }
  };

  // Save API keys to backend database
  const saveAPIKeys = async (keys: StoredAPIKey[]) => {
    try {
      const keyToSave = keys.find(k => k.exchange === selectedExchange && (k.account ?? '') === selectedAccount);

      if (keyToSave) {
        const response = await fetch(`${API_BASE_URL}/api/exchange/${selectedAccount ? 'strategy-account' : 'configure'}`, {
          method: 'POST',
          headers: getAuthHeaders(true),
          body: JSON.stringify({
            provider: selectedExchange,
            api_key: keyToSave.apiKey,
            api_secret: keyToSave.apiSecret,
            use_testnet: keyToSave.testnet && !selectedAccount,
            // Boxes ticked in an open delete question are not about these keys.
            ...(selectedAccount
              ? (deleteConfirmId ? NOTHING_CHECKED : checked)
              : { orders_closed: !deleteConfirmId && checked.orders_closed }),
          }),
        });

        if (response.ok) {
          setApiKeys(keys);
          success('API credentials saved to backend successfully!');
        } else {
          const errorData = await response.json().catch(() => ({ error: 'Unknown error' }));
          error(errorData.error || 'Failed to save API keys to backend');
          if (!selectedAccount) setRefusedFor(selectedExchange);
        }
      }
    } catch {
      error('Failed to save API keys - backend unreachable');
    }
  };

  const handleSaveAPIKey = (e: React.FormEvent) => {
    e.preventDefault();

    if (!formData.apiKey || !formData.apiSecret) {
      error('API Key and Secret are required');
      return;
    }

    // Validate API key format (Bitkub API keys are typically 64 characters, but accept any non-empty key)
    if (formData.apiKey.length < 10) {
      error('Invalid API Key format. Key too short.');
      return;
    }

    if (formData.apiSecret.length < 10) {
      error('Invalid API Secret format. Secret too short.');
      return;
    }

    // Check if exchange already exists
    const existingIndex = apiKeys.findIndex(k => k.exchange === selectedExchange && (k.account ?? '') === selectedAccount);

    const newKey: StoredAPIKey = {
      id: `key_${Date.now()}`,
      exchange: selectedExchange,
      account: selectedAccount || undefined,
      apiKey: formData.apiKey,
      apiSecret: formData.apiSecret,
      passphrase: formData.passphrase || undefined,
      testnet: formData.testnet && !selectedAccount,
      isActive: true,
      createdAt: new Date().toISOString(),
    };

    let updatedKeys = [...apiKeys];
    if (existingIndex >= 0) {
      updatedKeys[existingIndex] = newKey;
    } else {
      updatedKeys.push(newKey);
    }

    // Save to backend first, then localStorage
    saveAPIKeys(updatedKeys);
    setChecked(NOTHING_CHECKED);
    setFormData({ apiKey: '', apiSecret: '', passphrase: '', testnet: false });
  };

  const handleTestConnection = async (exchange: string) => {
    setIsTesting(exchange);

    // Get the API key
    const key = apiKeys.find(k => k.exchange === exchange);
    if (!key) {
      error('No API key found for this exchange');
      setIsTesting(null);
      return;
    }

    // Test connection by requesting balances from the stored key — do NOT re-POST the masked key
    try {
      const response = await fetch(`${API_BASE_URL}/api/exchange/balances`, {
        headers: getAuthHeaders(),
      });

      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw new Error(data.error || 'Connection failed');
      }

      // Success
      const provider = getExchangeProvider(exchange);
      success(`✅ Connected to ${provider?.name} successfully!`);

      // Update last used timestamp in state only — don't call saveAPIKeys with masked values
      setApiKeys(prev =>
        prev.map(k =>
          k.exchange === exchange ? { ...k, lastUsedAt: new Date().toISOString() } : k
        )
      );

    } catch (err) {
      error(`❌ Failed to connect to ${exchange}. Please verify your API credentials.`);
    } finally {
      setIsTesting(null);
    }
  };

  const handleDeleteKey = async (keyId: string) => {
    const keyToDelete = apiKeys.find(k => k.id === keyId);

    setChecked(NOTHING_CHECKED);
    try {
      // Delete from backend first
      if (keyToDelete) {
        const res = await fetch(`${API_BASE_URL}/api/exchange/${keyToDelete.account ? 'strategy-account' : 'configure'}`, {
          method: 'DELETE',
          headers: getAuthHeaders(true),
          body: JSON.stringify({ provider: keyToDelete.exchange, ...(keyToDelete.account ? checked : { orders_closed: checked.orders_closed }) }),
        });
        if (!res.ok) {
          // The message says what is still stored; the list then shows what the server uses now.
          const body = await res.json().catch(() => null);
          error(body?.error ? `API key: ${body.error}` : 'Failed to delete API key');
          setDeleteConfirmId(null);
          await loadAPIKeys();
          return;
        }
      }

      // Update state directly — no page reload needed
      const updatedKeys = apiKeys.filter(k => k.id !== keyId);
      setApiKeys(updatedKeys);
      setDeleteConfirmId(null);
      success('API key deleted successfully');
    } catch {
      error('Failed to delete API key');
    }
  };

  const handleToggleActive = (keyId: string) => {
    const updatedKeys = apiKeys.map(k =>
      k.id === keyId ? { ...k, isActive: !k.isActive } : k
    );
    saveAPIKeys(updatedKeys);
    info('API key status updated');
  };

  const getExchangeProvider = (exchange: string) => {
    return EXCHANGE_PROVIDERS[exchange as keyof typeof EXCHANGE_PROVIDERS];
  };

  const checks = (
    <div className="mt-1 space-y-1">
      {([
        ['coins_moved', 'I moved the coins these bots hold to the account they will use now'],
        ['coins_sold', 'I sold the coins these bots held: they forget them'],
        ['orders_closed', 'Required: I checked at the exchange that these bots have no open orders, and no fill is missing here'],
      ] as const).map(([name, text]) => (
        <label key={name} className="flex items-start gap-2 text-xs text-gray-600 dark:text-gray-400">
          <input
            type="checkbox"
            checked={checked[name]}
            onChange={(e) => setChecked({ ...checked, [name]: e.target.checked })}
            className="mt-1 w-3 h-3"
          />
          {text}
        </label>
      ))}
    </div>
  );

  // For the main keys: the kill switch cannot cancel with new keys what the old ones left open.
  const ordersClosedCheck = (
    <label className="mt-1 mb-1 flex items-start gap-2 text-xs text-gray-600 dark:text-gray-400">
      <input
        type="checkbox"
        checked={checked.orders_closed}
        onChange={(e) => setChecked({ ...NOTHING_CHECKED, orders_closed: e.target.checked })}
        className="mt-1 w-3 h-3"
      />
      I checked at the exchange that no order of the bots is open with the keys in use now (needed only when the server cannot see it)
    </label>
  );
  // Keys of the server's environment are not in the list: ask once it refused.
  const replacesMainKeys = !selectedAccount
    && (refusedFor === selectedExchange || apiKeys.some(k => k.exchange === selectedExchange && !k.account));

  return (
    <div className="h-full grid grid-cols-2 gap-2">
      {/* Left Column - Add API Key Form */}
      <Card variant="elevated" className="p-2 flex flex-col">
        <div className="flex items-center justify-between mb-2">
          <h2 className="text-xs font-semibold flex items-center gap-1">
            <Zap className="w-3 h-3 text-purple-600" />
            Add API Key
          </h2>
        </div>

        <form onSubmit={handleSaveAPIKey} className="space-y-2 flex-1">
          {/* Exchange Selector */}
          <div>
            <label htmlFor="key-exchange" className="block text-xs text-gray-600 dark:text-gray-400 mb-1">
              Exchange
            </label>
            <select
              id="key-exchange"
              value={selectedExchange}
              onChange={(e) => {
                setSelectedExchange(e.target.value);
                setChecked(NOTHING_CHECKED); // what was checked is about the exchange shown before
              }}
              className="w-full px-2 py-1 text-xs bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded-md"
            >
              {Object.entries(EXCHANGE_PROVIDERS).filter(([key]) => !selectedAccount || key === 'binance_th').map(([key, provider]) => (
                <option key={key} value={key}>
                  {provider.name} {provider.thaiExchange && '🇹🇭'}
                </option>
              ))}
            </select>
          </div>

          {/* Which bots use the keys */}
          <div>
            <label htmlFor="key-account" className="block text-xs text-gray-600 dark:text-gray-400 mb-1">
              Used by
            </label>
            <select
              id="key-account"
              value={selectedAccount}
              onChange={(e) => {
                setSelectedAccount(e.target.value);
                setChecked(NOTHING_CHECKED);
                if (e.target.value) setSelectedExchange('binance_th');
              }}
              className="w-full px-2 py-1 text-xs bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded-md"
            >
              <option value="">Main bot (and every bot without its own keys)</option>
              <option value="strategy">Grid, DCA and trend bots only</option>
            </select>
            {selectedAccount === 'strategy' && (
              <p role="note" className="mt-1 text-xs text-yellow-700 dark:text-yellow-400">
                Use the keys of a separate account or sub-account. First stop these bots with the kill switch, then
                sell the coins they hold or move them: they will not see the main account any more. Works on Binance TH only.
              </p>
            )}
            {selectedAccount === 'strategy' && !deleteConfirmId && checks}
            {replacesMainKeys && !deleteConfirmId && ordersClosedCheck}
          </div>

          {/* Testnet Toggle */}
          <div className="flex items-center justify-between">
            <label htmlFor="key-testnet" className="text-xs text-gray-600 dark:text-gray-400">Testnet</label>
            <input
              id="key-testnet"
              type="checkbox"
              checked={formData.testnet && !selectedAccount}
              disabled={!!selectedAccount}
              onChange={(e) => setFormData({ ...formData, testnet: e.target.checked })}
              className="w-3 h-3"
            />
          </div>

          {/* API Key */}
          <div>
            <label className="block text-xs text-gray-600 dark:text-gray-400 mb-1">
              API Key
            </label>
            <input
              type="text"
              placeholder="Enter API key"
              value={formData.apiKey}
              onChange={(e) => setFormData({ ...formData, apiKey: e.target.value })}
              className="w-full px-2 py-1 text-xs bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded-md"
            />
          </div>

          {/* API Secret */}
          <div>
            <label className="block text-xs text-gray-600 dark:text-gray-400 mb-1">
              API Secret
            </label>
            <input
              type="password"
              placeholder="Enter API secret"
              value={formData.apiSecret}
              onChange={(e) => setFormData({ ...formData, apiSecret: e.target.value })}
              className="w-full px-2 py-1 text-xs bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded-md"
            />
          </div>

          {/* Save Button */}
          <Button type="submit" fullWidth size="sm" className="mt-auto">
            💾 Save API Key
          </Button>
        </form>
      </Card>

      {/* Right Column - Existing Keys */}
      <div className="flex flex-col gap-2">
        <Card variant="elevated" className="p-2 flex-1 overflow-auto">
          <h2 className="text-xs font-semibold mb-2">Your API Keys</h2>

          {isLoading ? (
            <div className="text-center py-8 text-xs text-gray-500">Loading...</div>
          ) : authError ? (
            <div className="text-center py-8">
              <Key className="w-8 h-8 text-yellow-400 mx-auto mb-2" />
              <p className="text-xs text-yellow-600 dark:text-yellow-400 font-medium">Please log in to manage API keys</p>
            </div>
          ) : apiKeys.length === 0 ? (
            <div className="text-center py-8">
              <Key className="w-8 h-8 text-gray-300 dark:text-gray-600 mx-auto mb-2" />
              <p className="text-xs text-gray-500 dark:text-gray-400">No API keys configured</p>
              <p className="text-xs text-gray-400 mt-1">Add your first API key on the left</p>
            </div>
          ) : (
            <div className="space-y-2">
              {apiKeys.map((key) => {
                const provider = getExchangeProvider(key.exchange);
                return (
                  <div key={key.id} className="p-2 bg-gray-50 dark:bg-gray-800/50 rounded-md">
                    <div className="flex items-center justify-between mb-1">
                      <div className="flex items-center gap-2">
                        <span className="text-xs font-semibold">{provider.name}</span>
                        {provider.thaiExchange && <span>🇹🇭</span>}
                        {key.account === 'strategy' && (
                          <span className="text-xs bg-purple-100 dark:bg-purple-900/30 text-purple-700 dark:text-purple-300 px-1 rounded">
                            Grid, DCA, trend
                          </span>
                        )}
                        {key.testnet && (
                          <span className="text-xs bg-yellow-100 dark:bg-yellow-900/30 text-yellow-700 dark:text-yellow-400 px-1 rounded">
                            Testnet
                          </span>
                        )}
                      </div>
                      <div className="flex gap-1">
                        {!key.account && <button
                          onClick={() => handleToggleActive(key.id)}
                          className={key.isActive ? 'text-green-600' : 'text-gray-400'}
                          title={key.isActive ? 'Active' : 'Inactive'}
                        >
                          {key.isActive ? <CheckCircle className="w-3 h-3" /> : <XCircle className="w-3 h-3" />}
                        </button>}
                        {deleteConfirmId === key.id ? (
                          <>
                            <button
                              onClick={() => handleDeleteKey(key.id)}
                              className="text-xs text-red-600 hover:text-red-700 font-semibold"
                              aria-label="Confirm delete"
                            >
                              Yes
                            </button>
                            <button
                              onClick={() => {
                                setChecked(NOTHING_CHECKED);
                                setDeleteConfirmId(null);
                              }}
                              className="text-xs text-gray-500 hover:text-gray-700"
                              aria-label="Cancel delete"
                            >
                              No
                            </button>
                          </>
                        ) : (
                          <button
                            onClick={() => {
                              setChecked(NOTHING_CHECKED);
                              setDeleteConfirmId(key.id);
                            }}
                            className="text-red-600 hover:text-red-700"
                            aria-label="Delete API key"
                            title="Delete"
                          >
                            <Trash2 className="w-3 h-3" />
                          </button>
                        )}
                      </div>
                    </div>
                    {deleteConfirmId === key.id && key.account === 'strategy' && (
                      <p role="alert" className="mb-1 text-xs text-red-600 dark:text-red-400">
                        The grid, DCA and trend bots will trade on the main account again. Stop them first.
                      </p>
                    )}
                    {deleteConfirmId === key.id && (key.account === 'strategy' ? checks : ordersClosedCheck)}
                    <div className="text-xs text-gray-500 dark:text-gray-400">
                      Key: {key.apiKey.substring(0, 8)}...{key.apiKey.substring(-8)}
                    </div>
                    <div className="text-xs text-gray-400 mt-1">
                      Added: {new Date(key.createdAt).toLocaleDateString()}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </Card>
      </div>
    </div>
  );

}
