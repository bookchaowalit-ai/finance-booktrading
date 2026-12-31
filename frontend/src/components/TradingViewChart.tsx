/**
 * TradingView Chart Component
 * Real-time price charts with indicators
 */
'use client';

import { useEffect, useRef } from 'react';

interface TradingViewChartProps {
  symbol: string;
  interval?: string;
  theme?: 'light' | 'dark';
  height?: number;
}

export default function TradingViewChart({
  symbol = 'BINANCE:BTCUSDT',
  interval = '60',
  theme = 'dark',
  height = 400,
}: TradingViewChartProps) {
  const container = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const host = container.current;
    if (!host) return;

    // Each chart gets a box of its own, so closing it takes away the box and
    // never the script alone: the script reads its parent element when it runs.
    const box = document.createElement('div');
    box.className = 'tradingview-widget-container';
    box.style.height = `${height}px`;
    box.style.width = '100%';

    const script = document.createElement('script');
    script.src = 'https://s3.tradingview.com/external-embedding/embed-widget-advanced-chart.js';
    script.type = 'text/javascript';
    script.async = true;
    script.innerHTML = JSON.stringify({
      autosize: true,
      symbol: symbol,
      interval: interval,
      timezone: 'Asia/Bangkok',
      theme: theme,
      style: '1',
      locale: 'en',
      enable_publishing: false,
      allow_symbol_change: true,
      calendar: false,
      support_host: 'https://www.tradingview.com',
      hide_top_toolbar: false,
      save_image: false,
      include_in_homepage: false,
    });

    box.appendChild(script);
    host.appendChild(box);

    // The script can still be loading when the chart is replaced or closed, and
    // a removed script runs all the same. Browsers skip one that has moved to
    // another document, so the box goes to an empty one.
    return () => {
      document.implementation.createHTMLDocument('').adoptNode(box);
    };
  }, [symbol, interval, theme, height]);

  // No box of its own here: once loaded, the script sets the chart's height to
  // 100%, which has to mean the height of the element around this component.
  return <div ref={container} style={{ display: 'contents' }} />;
}
