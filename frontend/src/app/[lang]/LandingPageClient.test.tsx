import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import LandingPageClient from './LandingPageClient';

vi.mock('next/navigation', () => ({
  usePathname: () => '/th',
  useRouter: () => ({ push: vi.fn() }),
}));

describe('landing page', () => {
  const fetchMock = vi.fn(async () => new Response('{}', { status: 502 }));

  beforeEach(() => {
    fetchMock.mockClear();
    vi.stubGlobal('fetch', fetchMock);
    vi.stubGlobal('matchMedia', () => ({ matches: false }));
  });
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it('without a backend: says so, offers no login and calls no API', () => {
    render(<LandingPageClient lang="th" hosted={false} />);
    expect(screen.getByText('เว็บนี้เป็นหน้าแนะนำโปรเจกต์')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'เข้าสู่ระบบ' })).toBeNull();
    expect(screen.queryByRole('link', { name: 'ดูแดชบอร์ด' })).toBeNull();
    expect(screen.queryByText('ประสิทธิภาพเรียลไทม์')).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('with a backend: keeps login, dashboard and live figures', () => {
    render(<LandingPageClient lang="th" hosted />);
    expect(screen.getAllByRole('button', { name: 'เข้าสู่ระบบ' }).length).toBeGreaterThan(0);
    expect(screen.getByRole('link', { name: 'ดูแดชบอร์ด' }).getAttribute('href')).toBe(
      '/th/dashboard',
    );
    expect(screen.getByText('ประสิทธิภาพเรียลไทม์')).toBeTruthy();
    expect(fetchMock).toHaveBeenCalled();
  });
});
