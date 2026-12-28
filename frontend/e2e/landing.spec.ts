import { expect, test } from '@playwright/test';

test.describe('TradeBot Pro public landing page', () => {
  test('renders the Thai landing page in showcase or hosted mode', async ({ page }) => {
    await page.goto('/th');

    await expect(page).toHaveTitle(/TradeBot Pro/);
    await expect(page.getByRole('heading', { name: /เทรดอย่างชาญฉลาด/ })).toBeVisible();
    await expect(page.getByText('ระบบเทรดอัตโนมัติ', { exact: true })).toBeVisible();

    const showcaseNote = page.getByText('เว็บนี้เป็นหน้าแนะนำโปรเจกต์');
    const loginButton = page.getByRole('button', { name: 'เข้าสู่ระบบ' });
    // The managed server runs without a backend (playwright.config.ts), as on the
    // public site. A BASE_URL deployment (Docker) may have one and then offers login.
    const showcase = !process.env.BASE_URL || (await showcaseNote.count()) > 0;
    if (showcase) {
      await expect(showcaseNote).toBeVisible();
      await expect(page.getByRole('link', { name: 'ดูว่าทำอะไรได้' })).toHaveAttribute('href', '#features');
      await expect(loginButton).toHaveCount(0);
    } else {
      await expect(loginButton.first()).toBeVisible();
    }
  });

  test('redirects the root route to a supported locale', async ({ page }) => {
    await page.goto('/');

    await expect(page).toHaveURL(/\/((en)|(th))$/);
    await expect(page).toHaveTitle(/TradeBot Pro/);
  });
});
