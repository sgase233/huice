import { test, expect } from '@playwright/test';

test('助手头像跟随鼠标并随主题变化，减少动态效果时保持静止', async ({ page }) => {
  await page.route('**/api/v1/auth/me', route => route.fulfill({ json: { user: { id: 'reviewer-test', username: 'reviewer', role: 'reviewer', enterpriseId: null }, csrfToken: '0123456789abcdef', expiresAt: '2030-01-01T00:00:00Z' } }));
  await page.goto('/#assistant');
  const avatar = page.locator('.assistant-eye').first();
  const eye = avatar.locator('.eyt-eye').first();
  const group = avatar.locator('.eyt-ball g[clip-path] > g').first();
  await page.evaluate(() => { document.documentElement.dataset.theme = 'light'; });
  await expect(avatar.locator('.eyt-body')).toHaveCSS('fill', 'rgb(23, 23, 23)');
  await expect(eye).toHaveCSS('fill', 'rgb(255, 255, 255)');
  const frame = await page.locator('.assistant-page').boundingBox();
  const before = await group.getAttribute('transform');
  await page.mouse.move(frame!.x + frame!.width - 5, frame!.y + frame!.height / 2);
  await expect.poll(() => group.getAttribute('transform')).not.toBe(before);
  await page.evaluate(() => { document.documentElement.dataset.theme = 'dark'; });
  await expect(avatar.locator('.eyt-body')).toHaveCSS('fill', 'rgb(238, 238, 238)');
  await expect(eye).toHaveCSS('fill', 'rgb(32, 32, 32)');
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await expect(group).toHaveAttribute('transform', /translate\(38\.60 50\.00\)/);
  await page.mouse.move(frame!.x + 3, frame!.y + 3);
  await expect(group).toHaveAttribute('transform', /translate\(38\.60 50\.00\)/);
  const nav = page.getByRole('navigation', { name: '主导航' });
  await expect(nav.locator('.dock-item').last()).toHaveAttribute('aria-label', '惠说惠做');
  await nav.getByRole('button', { name: '收起侧边栏' }).click();
  await expect(nav.getByRole('button', { name: '惠说惠做' })).toBeVisible();
});

