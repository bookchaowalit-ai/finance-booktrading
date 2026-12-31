/**
 * Stop-Loss & Take-Profit Component
 * Risk management for grid trading
 */
'use client';

import { useState, useEffect } from 'react';
import { api } from '@/services/api';
import Card from '@/components/ui/Card';
import Button from '@/components/ui/Button';
import Toggle from '@/components/ui/Toggle';
import { Shield, TrendingUp, TrendingDown, AlertTriangle } from 'lucide-react';
import { useToast } from '@/components/ui/Toast';

interface StopLossTakeProfitProps {
  symbol: string;
  botMode?: 'GRID' | 'SIGNAL' | 'AUTO';
}

const DEFAULTS = {
  enableStopLoss: false,
  stopLossPercent: 5,
  enableTakeProfit: false,
  takeProfitPercent: 10,
  trailingStop: false,
  trailingPercent: 3,
};

export default function StopLossTakeProfit({ symbol, botMode }: StopLossTakeProfitProps) {
  const { success, error } = useToast();
  const [isSaving, setIsSaving] = useState(false);
  const [loadFailed, setLoadFailed] = useState(false);
  // The symbol whose settings are shown: saving before they load would
  // write the defaults, or another symbol's rule, over the saved one.
  const [loadedSymbol, setLoadedSymbol] = useState<string | null>(null);
  const [config, setConfig] = useState(DEFAULTS);

  // Load the saved rule whenever the symbol changes
  useEffect(() => {
    if (!symbol) return;
    let current = true;
    api.getSLTP(symbol).then((saved) => {
      if (!current) return;
      setLoadFailed(false);
      setLoadedSymbol(symbol);
      setConfig({
        enableStopLoss: saved.enabled && saved.stopLossPercent > 0,
        stopLossPercent: saved.stopLossPercent || DEFAULTS.stopLossPercent,
        enableTakeProfit: saved.enabled && saved.takeProfitPercent > 0,
        takeProfitPercent: saved.takeProfitPercent || DEFAULTS.takeProfitPercent,
        trailingStop: saved.enabled && saved.trailingStop,
        trailingPercent: saved.trailingStopPercent || DEFAULTS.trailingPercent,
      });
    }).catch(() => {
      if (!current) return;
      setLoadFailed(true);
      setLoadedSymbol(null);
      setConfig(DEFAULTS);
    });
    return () => { current = false; };
  }, [symbol]);

  const handleSave = async () => {
    // An empty field is NaN: it must not be saved as "off".
    if (config.enableStopLoss && !(config.stopLossPercent > 0 && config.stopLossPercent < 100)) {
      error('Stop-loss must be more than 0% and less than 100%');
      return;
    }
    if (config.enableTakeProfit && !(config.takeProfitPercent > 0)) {
      error('Take-profit must be more than 0%');
      return;
    }
    if (config.trailingStop && !(config.trailingPercent > 0 && config.trailingPercent < 100)) {
      error('Trailing stop must be more than 0% and less than 100%');
      return;
    }

    setIsSaving(true);
    try {
      await api.setSLTP({
        symbol,
        stopLossPercent: config.enableStopLoss ? config.stopLossPercent : 0,
        takeProfitPercent: config.enableTakeProfit ? config.takeProfitPercent : 0,
        trailingStop: config.trailingStop,
        trailingStopPercent: config.trailingStop ? config.trailingPercent : 0,
        enabled: config.enableStopLoss || config.enableTakeProfit || config.trailingStop,
      });
      setLoadFailed(false);
      success('Risk management settings saved');
    } catch {
      error('The save was not confirmed. Reload the page to see which settings are in force.');
    } finally {
      setIsSaving(false);
    }
  };

  const riskRewardRatio = config.enableStopLoss && config.enableTakeProfit
    ? (config.takeProfitPercent / config.stopLossPercent).toFixed(2)
    : 0;

  return (
    <Card variant="elevated" className="p-4">
      <div className="flex items-center gap-2 mb-4">
        <Shield className="w-4 h-4 text-blue-600" />
        <h3 className="text-sm font-semibold text-gray-900 dark:text-white">
          Stop-Loss & Take-Profit
        </h3>
      </div>

      <div className="space-y-4">
        {/* Stop-Loss */}
        <div className="p-3 bg-red-50 dark:bg-red-900/10 rounded-lg">
          <div className="flex items-center justify-between mb-3">
            <div className="flex items-center gap-2">
              <TrendingDown className="w-4 h-4 text-red-600" />
              <span className="text-sm font-medium text-gray-900 dark:text-white">
                Stop-Loss
              </span>
            </div>
            <Toggle
              checked={config.enableStopLoss}
              onChange={(checked) =>
                setConfig((prev) => ({ ...prev, enableStopLoss: checked }))
              }
              size="sm"
            />
          </div>

          {config.enableStopLoss && (
            <div className="space-y-3">
              <div>
                <label className="block text-xs text-gray-600 dark:text-gray-400 mb-1">
                  Stop-Loss Percentage
                </label>
                <input
                  type="number"
                  value={Number.isNaN(config.stopLossPercent) ? '' : config.stopLossPercent}
                  onChange={(e) =>
                    setConfig((prev) => ({ ...prev, stopLossPercent: parseFloat(e.target.value) }))
                  }
                  className="w-full px-3 py-2 text-xs bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded-md"
                  step="0.1"
                  min="0.1"
                  max="50"
                />
              </div>
            </div>
          )}
        </div>

        {/* Take-Profit */}
        <div className="p-3 bg-green-50 dark:bg-green-900/10 rounded-lg">
          <div className="flex items-center justify-between mb-3">
            <div className="flex items-center gap-2">
              <TrendingUp className="w-4 h-4 text-green-600" />
              <span className="text-sm font-medium text-gray-900 dark:text-white">
                Take-Profit
              </span>
            </div>
            <Toggle
              checked={config.enableTakeProfit}
              onChange={(checked) =>
                setConfig((prev) => ({ ...prev, enableTakeProfit: checked }))
              }
              size="sm"
            />
          </div>

          {config.enableTakeProfit && (
            <div className="space-y-3">
              <div>
                <label className="block text-xs text-gray-600 dark:text-gray-400 mb-1">
                  Take-Profit Percentage
                </label>
                <input
                  type="number"
                  value={Number.isNaN(config.takeProfitPercent) ? '' : config.takeProfitPercent}
                  onChange={(e) =>
                    setConfig((prev) => ({ ...prev, takeProfitPercent: parseFloat(e.target.value) }))
                  }
                  className="w-full px-3 py-2 text-xs bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded-md"
                  step="0.1"
                  min="0.1"
                  max="200"
                />
              </div>
            </div>
          )}
        </div>

        {/* Risk/Reward Ratio */}
        {config.enableStopLoss && config.enableTakeProfit && (
          <div className="p-3 bg-blue-50 dark:bg-blue-900/10 rounded-lg">
            <div className="flex items-center justify-between text-xs">
              <span className="text-gray-600 dark:text-gray-400">
                Risk/Reward Ratio:
              </span>
              <span
                className={`font-bold ${parseFloat(riskRewardRatio as string) >= 2
                    ? 'text-green-600'
                    : 'text-amber-600'
                  }`}
              >
                1:{riskRewardRatio}
              </span>
            </div>
            <p className="text-xs text-gray-500 mt-1">
              {parseFloat(riskRewardRatio as string) >= 2
                ? '✅ Good risk/reward ratio'
                : '⚠️ Consider higher take-profit or lower stop-loss'}
            </p>
          </div>
        )}

        {/* Trailing Stop */}
        <div className="p-3 bg-gray-50 dark:bg-gray-800/50 rounded-lg">
          <div className="flex items-center justify-between mb-3">
            <div className="flex items-center gap-2">
              <Shield className="w-4 h-4 text-purple-600" />
              <span className="text-sm font-medium text-gray-900 dark:text-white">
                Trailing Stop
              </span>
            </div>
            <Toggle
              checked={config.trailingStop}
              onChange={(checked) =>
                setConfig((prev) => ({ ...prev, trailingStop: checked }))
              }
              size="sm"
            />
          </div>

          {config.trailingStop && (
            <div>
              <label className="block text-xs text-gray-600 dark:text-gray-400 mb-1">
                Trailing Percentage
              </label>
              <input
                type="number"
                value={Number.isNaN(config.trailingPercent) ? '' : config.trailingPercent}
                onChange={(e) =>
                  setConfig((prev) => ({
                    ...prev,
                    trailingPercent: parseFloat(e.target.value),
                  }))
                }
                className="w-full px-3 py-2 text-xs bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded-md"
                step="0.1"
                min="0.1"
                max="20"
              />
              <p className="text-xs text-gray-500 mt-1">
                Stop-loss will follow price up by {config.trailingPercent}%
              </p>
            </div>
          )}
        </div>

        <div className="space-y-1 text-xs text-gray-600 dark:text-gray-400">
          <p>
            Applies to {symbol} in Grid and Auto mode, from the average price the bot bought at. When a level is hit, the
            bot sells everything it bought in this run at the market price. After a stop, the grid buys nothing more until
            you stop and start the bot.
          </p>
          <p>
            It works only while the bot is running. If the server restarts, start the same bot on the same symbol again and
            it goes on with its coins. If you stop the bot, its coins are yours to look after.
          </p>
          <p>
            Do not sell the bot&apos;s coins by hand while it runs. If you hold more of the same coin, it cannot tell them
            apart and may sell yours.
          </p>
          <p>
            Not used on Bitkub: the grid has no stop there, and Auto uses the levels it was started with. Auto also uses
            those when everything here is off.
          </p>
        </div>

        {botMode === 'SIGNAL' && (
          <p role="status" className="flex items-start gap-2 text-xs text-amber-700 dark:text-amber-400">
            <AlertTriangle className="w-3 h-3 mt-0.5 shrink-0" />
            Signal mode does not track positions, so these settings are not used in it.
          </p>
        )}
        {loadFailed && (
          <p role="alert" className="flex items-start gap-2 text-xs text-red-700 dark:text-red-400">
            <AlertTriangle className="w-3 h-3 mt-0.5 shrink-0" />
            The saved settings could not be loaded, so they cannot be changed here. Reload the page to try again.
          </p>
        )}

        {/* Save Button */}
        <Button fullWidth onClick={handleSave} size="sm" disabled={isSaving || loadedSymbol !== symbol}>
          {isSaving ? 'Saving...' : 'Save Risk Management'}
        </Button>
      </div>
    </Card>
  );
}
