import { render } from '@testing-library/react';
import { StrictMode } from 'react';
import { describe, expect, it } from 'vitest';

import TradingViewChart from './TradingViewChart';

const scripts = (root: ParentNode) => [...root.querySelectorAll('script')];

// TradingView's script does this with its own tag once it has loaded.
const runLoadedScript = (script: HTMLScriptElement) =>
  (script.parentNode as HTMLElement).querySelector('.tradingview-widget-copyright');

describe('TradingViewChart', () => {
  it('takes a script that is still loading out of the page when the chart closes', () => {
    const view = render(<TradingViewChart symbol="BINANCE:BTCUSDT" />);
    const [script] = scripts(view.container);

    view.unmount();

    // Browsers do not run a script that has moved to another document.
    expect(script.ownerDocument).not.toBe(document);
    expect(() => runLoadedScript(script)).not.toThrow();
  });

  it('shows only the newest chart when the coin changes before the script loads', () => {
    const view = render(<TradingViewChart symbol="BINANCE:BTCUSDT" />);
    const [first] = scripts(view.container);

    view.rerender(<TradingViewChart symbol="BINANCE:ETHUSDT" />);

    const now = scripts(view.container);
    expect(now).toHaveLength(1);
    expect(JSON.parse(now[0].innerHTML).symbol).toBe('BINANCE:ETHUSDT');
    expect(first.ownerDocument).not.toBe(document);
    expect(() => runLoadedScript(first)).not.toThrow();
  });

  it('keeps one chart when React mounts it twice in development', () => {
    const view = render(
      <StrictMode>
        <TradingViewChart symbol="BINANCE:BTCUSDT" />
      </StrictMode>
    );

    expect(scripts(view.container)).toHaveLength(1);
  });
});
