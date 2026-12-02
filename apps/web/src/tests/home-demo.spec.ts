import { expect, test } from '@playwright/test';

for (const [width, height, bar] of [[1440, 900, 72], [390, 844, 60]]) {
  test(`封面与时间线可随滚动往返 · ${width}`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await page.goto('/demo/home');
    const cover = page.locator('.hd-cover');
    await expect(cover).toHaveCSS('height', height + 'px');
    await expect.poll(() => page.locator('picture img').evaluate(el => (el as HTMLImageElement).naturalWidth)).toBeGreaterThan(0);
    const scroll = (y: number) => page.evaluate(y => scrollTo({ top: y, behavior: 'instant' }), y);
    await scroll(height / 2);
    await expect.poll(() => cover.evaluate(el => el.clientHeight)).toBeLessThan(height - 100);
    expect(await cover.evaluate(el => el.clientHeight)).toBeGreaterThan(bar);
    await page.locator('.hd-evidence').scrollIntoViewIfNeeded();
    await expect(cover).toHaveCSS('height', bar + 'px');
    await expect.poll(() => page.locator('.hd-marker[data-reached]').count()).toBeGreaterThan(1);
    await page.locator('footer').scrollIntoViewIfNeeded();
    await expect(page.getByText('让政策信息更清晰，让每一步核对有迹可循。')).toBeInViewport();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await scroll(0);
    await expect(cover).toHaveCSS('height', height + 'px');
  });
}

test('减少动态效果，深色主题与认证入口', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce', colorScheme: 'dark' });
  await page.route('**/api/v1/auth/me', route => route.fulfill({ status: 401, json: { error: { code: 'UNAUTHENTICATED', message: '需要登录', details: {} } } }));
  await page.goto('/demo/home');
  await page.reload();
  await expect(page.locator('.hd-cover')).toHaveCSS('position', 'relative');
  await expect(page.locator('.hd')).toHaveCSS('background-color', 'rgb(23, 23, 23)');
  for (const label of ['登录', '注册']) {
    await page.getByRole('link', { name: label, exact: true }).click();
    await expect(page.getByRole('heading', { name: label, exact: true })).toBeVisible();
    await page.goBack();
    await expect(page.getByRole('heading', { name: /看懂政策/ })).toBeVisible();
  }
  await page.route('**/api/v1/auth/me', route => route.fulfill({ json: { user: { id: 'example', username: 'example', role: 'enterprise', enterpriseId: null }, csrfToken: 'test-example-token', expiresAt: '2030-01-01T00:00:00Z' } }));
  await page.getByRole('link', { name: '注册', exact: true }).click();
  await expect(page.getByRole('button', { name: '账号与退出' })).toBeVisible();
});
