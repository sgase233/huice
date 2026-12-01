import { test, expect } from '@playwright/test';

test('侧边栏和助手头像适配主题且不跟随鼠标，用户消息只显示气泡', async ({ page }) => {
  await page.route('**/api/v1/auth/me', route => route.fulfill({ json: { user: { id: 'reviewer-test', username: 'reviewer', role: 'reviewer', enterpriseId: null }, csrfToken: '0123456789abcdef', expiresAt: '2030-01-01T00:00:00Z' } }));
  await page.goto('/#assistant');
  const nav = page.getByRole('navigation', { name: '主导航' });
  const icon = nav.getByRole('button', { name: '惠说惠做' }).locator('.eyt');
  const avatar = page.locator('.assistant-eye').first();
  for (const element of [icon, avatar]) {
    await page.evaluate(() => { document.documentElement.dataset.theme = 'light'; });
    await expect(element.locator('.eyt-body')).toHaveCSS('fill', 'rgb(153, 153, 153)');
    await expect(element.locator('.eyt-eye').first()).toHaveCSS('fill', 'rgb(0, 0, 0)');
    await page.evaluate(() => { document.documentElement.dataset.theme = 'dark'; });
    await expect(element.locator('.eyt-body')).toHaveCSS('fill', 'rgb(153, 153, 153)');
    await expect(element.locator('.eyt-eye').first()).toHaveCSS('fill', 'rgb(255, 255, 255)');
  }
  const groups = page.locator('.eyt-ball g[clip-path] > g:first-child');
  await expect(groups.first()).toHaveAttribute('transform', /translate\(38\.60 50\.00\)/);
  await page.mouse.move(700, 300);
  await page.waitForTimeout(300);
  for (const group of await groups.all()) await expect(group).toHaveAttribute('transform', /translate\(38\.60 50\.00\)/);
  await page.getByRole('button', { name: '研发费用 12 万元', exact: true }).click();
  await page.getByRole('button', { name: '发送' }).click();
  const userMessage = page.locator('.assistant-message.is-user');
  await expect(userMessage).toContainText('研发费用 12 万元');
  await expect(userMessage.locator('.assistant-avatar, strong')).toHaveCount(0);
  await nav.getByRole('button', { name: '收起侧边栏' }).click();
  await expect(nav.getByRole('button', { name: '惠说惠做' })).toBeVisible();
});
