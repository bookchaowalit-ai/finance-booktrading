import { expect, test } from '@playwright/test';

test.describe('BookFinance public landing page', () => {
  test('renders the Thai landing page as a showcase without a backend', async ({ page }) => {
    await page.goto('/th');

    await expect(page).toHaveTitle(/BookFinance/);
    await expect(page.getByRole('heading', { name: /เทรดอย่างชาญฉลาด/ })).toBeVisible();
    await expect(page.getByText('ระบบเทรดอัตโนมัติ', { exact: true })).toBeVisible();
    // No BACKEND_URL here, as on the public site: the page is a project showcase.
    await expect(page.getByText('เว็บนี้เป็นหน้าแนะนำโปรเจกต์')).toBeVisible();
    await expect(page.getByRole('link', { name: 'ดูว่าทำอะไรได้' })).toHaveAttribute('href', '#features');
    await expect(page.getByRole('button', { name: 'เข้าสู่ระบบ' })).toHaveCount(0);
  });

  test('redirects the root route to a supported locale', async ({ page }) => {
    await page.goto('/');

    await expect(page).toHaveURL(/\/((en)|(th))$/);
    await expect(page).toHaveTitle(/BookFinance/);
  });
});
