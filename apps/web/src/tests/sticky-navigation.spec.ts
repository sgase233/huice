import { expect, test } from '@playwright/test';

for (const viewport of [{ width: 1280, height: 700 }, { width: 390, height: 700 }]) {
  test(`工作台导航在滚动时保持可见 ${viewport.width}px`, async ({ page }) => {
    await page.setViewportSize(viewport);
    await page.route('**/api/v1/auth/me', route => route.fulfill({ json: { user: { id: 'u', username: 'demo', role: 'enterprise', enterpriseId: null }, csrfToken: '0123456789abcdef', expiresAt: '2030-01-01T00:00:00Z' } }));
    await page.goto('/#enterprise');
    const header = page.locator('.real-site-header');
    const nav = page.getByRole('navigation', { name: '主导航' });
    await expect(nav).toBeVisible();
    const initial = await nav.boundingBox();
    await page.evaluate(() => window.scrollTo({ top: 600, behavior: 'instant' }));
    await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(100);
    await expect.poll(async () => (await header.boundingBox())?.y).toBeCloseTo(0, 0);
    const after = await nav.boundingBox();
    const headerBox = await header.boundingBox();
    expect(after).not.toBeNull(); expect(headerBox).not.toBeNull(); expect(initial).not.toBeNull();
    expect(after!.y).toBeGreaterThanOrEqual(headerBox!.height - 2);
    expect(after!.y).toBeLessThanOrEqual(headerBox!.height + 2);
    await expect(page.getByRole('button', { name: '切换深色模式' })).toBeVisible();
    await expect(page.getByRole('button', { name: '企业画像' })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  });
}


test('深色模式下收起的侧边栏滚动后仍可操作', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 600 });
  await page.route('**/api/v1/auth/me', route => route.fulfill({ json: { user: { id: 'u', username: 'demo', role: 'enterprise', enterpriseId: null }, csrfToken: '0123456789abcdef', expiresAt: '2030-01-01T00:00:00Z' } }));
  await page.goto('/#enterprise');
  await page.getByRole('button', { name: '切换深色模式' }).click();
  await page.getByRole('button', { name: '收起侧边栏' }).click();
  await page.evaluate(() => window.scrollTo({ top: 500, behavior: 'instant' }));
  await expect(page.getByRole('button', { name: '展开侧边栏' })).toBeVisible();
  await expect(page.getByRole('button', { name: '企业画像' })).toBeVisible();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
});
