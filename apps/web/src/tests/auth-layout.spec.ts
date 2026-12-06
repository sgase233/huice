import { expect, test } from '@playwright/test';

test.beforeEach(async ({ page }) => {
  await page.route('**/api/v1/auth/me', route => route.fulfill({ status: 401, json: { error: { code: 'UNAUTHENTICATED', message: '请登录', details: {} } } }));
});

test('正式登录卡片适应桌面视口，注册表单内部滚动', async ({ page }) => {
  for (const viewport of [{ width: 1440, height: 900 }, { width: 1366, height: 650 }]) {
    await page.setViewportSize(viewport);
    await page.goto('/#enterprise');
    await page.reload();
    const card = page.locator('.login-demo-card');
    const before = await card.boundingBox();
    expect(before!.width).toBeLessThanOrEqual(820);
    expect(before!.height).toBeLessThanOrEqual(520);
    expect(await page.evaluate(() => document.documentElement.scrollHeight <= innerHeight)).toBe(true);
    await page.getByRole('button', { name: '注册账号' }).click();
    await expect(page.getByRole('heading', { name: '注册', exact: true })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollHeight <= innerHeight)).toBe(true);
    expect(await page.locator('.login-demo-scroll').evaluate(el => el.scrollHeight > el.clientHeight)).toBe(true);
    expect((await card.boundingBox())?.height).toBe(before?.height);
  }
});

test('正式表单及面板切换时渐隐渐显，减少动态效果时立即切换', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'no-preference' });
  await page.goto('/#enterprise');
  const form = page.locator('.login-demo-scroll');
  const message = page.locator('.login-demo-message');
  await page.getByRole('button', { name: '注册账号' }).click();
  await expect(form).toHaveClass(/is-fading/);
  await expect(form).toHaveAttribute('inert', '');
  await expect(message).toHaveClass(/is-fading/);
  await expect(page.getByRole('heading', { name: '注册', exact: true })).toBeVisible();
  await expect.poll(() => message.evaluate(el => Number(getComputedStyle(el).opacity))).toBe(1);
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.getByRole('button', { name: '返回登录' }).click();
  await expect(page.getByRole('heading', { name: '登录', exact: true })).toBeVisible();
  await expect(form).not.toHaveAttribute('inert');
  expect(await message.evaluate(el => parseFloat(getComputedStyle(el).transitionDuration))).toBeLessThan(0.001);
});
