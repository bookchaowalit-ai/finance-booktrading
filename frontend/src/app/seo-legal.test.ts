import { readFileSync } from 'node:fs';
import { describe, expect, it, vi } from 'vitest';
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

// Interface coverage (ADR-0015 §1.2, product): SEO basics and footer links to privacy and status.
describe('SEO basics and legal links', () => {
  it('has Open Graph metadata', () => {
    expect(metadata.openGraph?.title).toBeTruthy();
    expect(metadata.openGraph?.description).toBeTruthy();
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
