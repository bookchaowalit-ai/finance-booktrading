import { readFileSync } from 'node:fs';
import { describe, expect, it, vi } from 'vitest';
import { en } from '@/i18n/translations/en';
import { th } from '@/i18n/translations/th';
import robots from './robots';
import sitemap from './sitemap';

// Drops the AI training opt-out rule (the first rule, ai-training-opt-out) so the assertions
// below keep checking the site's own robots rules; the opt-out itself is tested at the end.
function stripAiOptOut<T extends { rules?: unknown }>(result: T): T {
  const rules = (Array.isArray(result.rules) ? result.rules : [result.rules]).slice(1);
  return { ...result, rules: rules.length === 1 ? rules[0] : rules } as T;
}


// next/font only works inside a Next build; the metadata needs none of it.
vi.mock('next/font/google', () => ({ Inter: () => ({ className: 'f', variable: 'v' }) }));
vi.mock('next/font/local', () => ({ default: () => ({ className: 'f', variable: 'v' }) }));
const { metadata } = await import('./[lang]/layout');
const { metadata: rootMetadata } = await import('./layout');
const { metadata: notFoundMetadata } = await import('./not-found');

const NAME = 'TradeBot Pro';

// Interface coverage (ADR-0015 §1.2, product): SEO basics and footer links to privacy and status.
describe('SEO basics and legal links', () => {
  it('has Open Graph metadata', () => {
    expect(metadata.openGraph?.title).toBeTruthy();
    expect(metadata.openGraph?.description).toBeTruthy();
  });

  // BookFinance is a different product, so the tab and the share card must carry the name on the page.
  it('uses the name shown on the page in the tab, description and share data, with no profit promise', () => {
    const landing = readFileSync('src/app/[lang]/LandingPageClient.tsx', 'utf8');
    expect(landing).toContain(`<span className="text-xl font-bold">${NAME}</span>`);
    expect(en['brand.name']).toBe(NAME);
    expect(th['brand.name']).toBe(NAME);

    expect(metadata.title).toBe(NAME);
    expect(rootMetadata.title).toBe(NAME);
    expect(metadata.openGraph.siteName).toBe(NAME);
    for (const text of [
      metadata.description,
      metadata.openGraph.title,
      metadata.openGraph.description,
      rootMetadata.description,
      notFoundMetadata.title,
    ]) {
      expect(text).toContain(NAME);
      expect(text).not.toMatch(/BookFinance/i);
      expect(text).not.toMatch(/profit|guarantee|earn|returns|passive income|กำไร|การันตี|รับประกัน|ผลตอบแทน/i);
    }
  });

  it('robots.txt points at a sitemap of both locales and keeps the dashboard out', () => {
    const r = stripAiOptOut(robots());
    expect(r.sitemap).toBe('https://booktrading.bookchaowalit.com/sitemap.xml');
    const rules = Array.isArray(r.rules) ? r.rules[0] : r.rules;
    expect(rules.disallow).toEqual(expect.arrayContaining(['/en/dashboard', '/th/dashboard']));
    expect(sitemap().map((e) => e.url)).toEqual(['https://booktrading.bookchaowalit.com/en', 'https://booktrading.bookchaowalit.com/th']);
  });

  it('the landing footer links privacy and the status page', () => {
    const src = readFileSync('src/app/[lang]/LandingPageClient.tsx', 'utf8');
    expect(src).toContain('href="https://bookchaowalit.com/privacy"');
    expect(src).toContain('href="https://monitor.bookchaowalit.com/"');
  });
});

describe("AI training opt-out (ai-training-opt-out)", () => {
  it("puts the training-crawler rule first and leaves search engines and AI assistants out of it", async () => {
    const { default: robotsRoute } = await import("./robots");
    const result = robotsRoute();
    const first = (result.rules as { userAgent?: string | string[]; disallow?: string | string[] }[])[0];
    expect(first.disallow).toBe("/");
    expect(first.userAgent).toEqual(expect.arrayContaining(["GPTBot", "CCBot", "Google-Extended", "Applebot-Extended"]));
    for (const bot of ["Googlebot", "Bingbot", "Applebot", "ChatGPT-User", "OAI-SearchBot", "Claude-User"]) {
      expect(first.userAgent).not.toContain(bot);
    }
  });
});
