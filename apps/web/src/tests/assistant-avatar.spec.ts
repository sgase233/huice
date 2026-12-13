import { test, expect } from '@playwright/test';

test('侧边栏按区域跟随鼠标，头像只眨眼且适配主题', async ({ page }) => {
  await page.route('**/api/v1/auth/me', route => route.fulfill({ json: { user: { id: 'reviewer-test', username: 'reviewer', role: 'reviewer', enterpriseId: null }, csrfToken: '0123456789abcdef', expiresAt: '2030-01-01T00:00:00Z' } }));
  await page.route('**/api/v1/assistant/session', route => route.fulfill({ json: { messages: [] } }));
  await page.route('**/api/v1/assistant/messages', route => route.fulfill({ json: { kind: 'reply', text: '已收到', items: [] } }));
  await page.goto('/#assistant');
  const nav = page.getByRole('navigation', { name: '主导航' });
  const icon = nav.getByRole('button', { name: '惠说惠做' }).locator('.eyt');
  const avatar = page.locator('.assistant-eye').first();
  for (const element of [icon, avatar]) {
    await page.evaluate(() => { document.documentElement.dataset.theme = 'light'; });
    await expect(element.locator('.eyt-body')).toHaveCSS('fill', 'rgb(197, 197, 197)');
    await expect(element.locator('.eyt-eye').first()).toHaveCSS('fill', 'rgb(0, 0, 0)');
    await page.evaluate(() => { document.documentElement.dataset.theme = 'dark'; });
    await expect(element.locator('.eyt-body')).toHaveCSS('fill', 'rgb(153, 153, 153)');
    await expect(element.locator('.eyt-eye').first()).toHaveCSS('fill', 'rgb(255, 255, 255)');
  }
  const iconEye = icon.locator('.eyt-ball g[clip-path] > g').first();
  const avatarEye = avatar.locator('.eyt-ball g[clip-path] > g').first();
  const centered = /translate\(38\.60 50\.00\)/;
  await expect(iconEye).toHaveAttribute('transform', centered);
  await page.locator('.site-header').hover({ position: { x: 500, y: 30 } });
  await expect.poll(() => iconEye.getAttribute('transform')).not.toMatch(centered);
  await expect(avatarEye).toHaveAttribute('transform', centered);
  await page.locator('.assistant-conversation').hover();
  await expect(iconEye).toHaveAttribute('transform', centered, { timeout: 3000 });
  await nav.getByRole('button', { name: '企业画像' }).hover();
  await expect(iconEye).toHaveAttribute('transform', centered);
  // Idle faces must not randomly glance after the former five-second timer.
  await page.waitForTimeout(5500);
  await expect(iconEye).toHaveAttribute('transform', centered);
  await expect(avatarEye).toHaveAttribute('transform', centered);
  const eye = avatar.locator('.eyt-eye').first();
  await expect.poll(async () => Number(await eye.getAttribute('height')), { timeout: 3000, intervals: [30] }).toBeLessThan(10);
  await page.getByRole('button', { name: '研发费用 12 万元', exact: true }).click();
  await page.getByRole('button', { name: '发送' }).click();
  const userMessage = page.locator('.assistant-message.is-user');
  await expect(userMessage).toContainText('研发费用 12 万元');
  await expect(userMessage.locator('.assistant-avatar, strong')).toHaveCount(0);
  await nav.getByRole('button', { name: '收起侧边栏' }).click();
  await expect(nav.getByRole('button', { name: '惠说惠做' })).toBeVisible();
});
