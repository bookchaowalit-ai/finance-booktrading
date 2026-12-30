import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import React from 'react';

vi.mock('next/navigation', () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => '/en/dashboard' }));

import DailyReportPage from '@/app/[lang]/dashboard/daily-report/page';
import EvidencePage from '@/app/[lang]/dashboard/evidence/page';
import ResearchPage from '@/app/[lang]/dashboard/research/page';
import Sidebar from '@/components/Sidebar';

// What each page shows when nothing answers: its heading, or a message that says so.
const pages: Record<string, [React.ComponentType, RegExp]> = {
  'daily report': [DailyReportPage, /Daily Report/],
  evidence: [EvidencePage, /evidence|หลักฐาน/i],
  research: [ResearchPage, /Unable to load research data/],
};
const sidebar = () => render(<Sidebar isCollapsed={false} onToggle={() => {}} isMobileOpen={false} onMobileClose={() => {}} />);
const links = (view: ReturnType<typeof render>) =>
  [...new Set([...view.container.querySelectorAll('a')].map((a) => a.getAttribute('href') ?? ''))].filter((href) => href.includes('/dashboard'));

beforeEach(() => localStorage.clear());
afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe('core pages', () => {
  for (const [name, [Page, shown]] of Object.entries(pages)) {
    it(`${name}: opens when every request failed`, async () => {
      vi.stubGlobal('fetch', async () => new Response('{"error":"down"}', { status: 503 }));
      render(<Page />);
      expect((await screen.findAllByText(shown, {}, { timeout: 25_000 })).length).toBeGreaterThan(0);
    }, 30_000);
  }
});

describe('sidebar', () => {
  it('holds only the core pages and the docs by default', () => {
    vi.stubEnv('NEXT_PUBLIC_ADVANCED_UI', '');
    const found = links(sidebar()).map((href) => href.replace(/^\/\w\w/, '')).sort();
    expect(found).toEqual(['/dashboard', '/dashboard/daily-report', '/dashboard/docs', '/dashboard/evidence', '/dashboard/research', '/dashboard/system']);
    expect(screen.queryByText(/advanced|ขั้นสูง/i)).not.toBeInTheDocument();
  });

  it('offers the advanced pages when they are switched on', () => {
    vi.stubEnv('NEXT_PUBLIC_ADVANCED_UI', 'true');
    sidebar();
    expect(screen.getAllByText(/advanced|ขั้นสูง/i).length).toBeGreaterThan(0);
  });
});
