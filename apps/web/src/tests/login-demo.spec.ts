import { test, expect } from '@playwright/test';

test('桌面视口内页面无滚动，注册内容在卡片内滚动', async ({ page }) => {
  for (const viewport of [{ width: 1440, height: 900 }, { width: 1366, height: 650 }]) {
    await page.setViewportSize(viewport);
    await page.goto('/demo/login');
    const card = page.locator('.login-demo-card');
    const before = await card.boundingBox();
    expect(before!.width).toBeLessThanOrEqual(820);
    expect(before!.height).toBeLessThanOrEqual(520);
    const pageFits = () => page.evaluate(() => document.documentElement.scrollHeight <= window.innerHeight);
    expect(await pageFits()).toBe(true);
    await page.getByRole('button', { name: '注册', exact: true }).click();
    await expect(page.getByRole('heading', { name: '创建账号' })).toBeVisible();
    expect(await pageFits()).toBe(true);
    expect(await page.locator('.login-demo-scroll').evaluate(el => el.scrollHeight > el.clientHeight)).toBe(true);
    const after = await card.boundingBox();
    expect(after?.height).toBe(before?.height);
  }
});

test('输入框标签在聚焦和填写后上浮，清空后复位', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('/demo/login');
  for (const theme of ['light', 'dark']) {
    if (theme === 'dark') await page.getByRole('button', { name: '切换深色模式' }).click();
    const input = page.getByLabel('用户名');
    const label = input.locator('..').locator('span');
    const position = () => label.evaluate(el => el.getBoundingClientRect().top);
    const initial = await position();
    await input.focus();
    await expect.poll(position).toBeLessThan(initial - 5);
    await input.fill('demo');
    await input.blur();
    await expect.poll(position).toBeLessThan(initial - 5);
    await input.fill('');
    await input.blur();
    await expect.poll(position).toBeGreaterThan(initial - 2);
  }
});

test('表单切换时先淡出再淡入，减少动态效果时立即切换', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'no-preference' });
  await page.goto('/demo/login');
  const form = page.locator('.login-demo-scroll');
  const message = page.locator('.login-demo-message');
  await page.getByRole('button', { name: '注册', exact: true }).click();
  await expect(form).toHaveClass(/is-fading/);
  await expect(message).toHaveClass(/is-fading/);
  await expect(message.getByRole('heading', { name: '你好，朋友' })).toBeAttached();
  await expect(form).toHaveAttribute('inert', '');
  await expect(page.getByRole('heading', { name: '创建账号' })).toBeVisible();
  await expect(form).not.toHaveClass(/is-fading/);
  await expect(message.getByRole('heading', { name: '欢迎回来' })).toBeVisible();
  await expect(message).not.toHaveClass(/is-fading/);
  await expect.poll(() => form.evaluate(el => Number(getComputedStyle(el).opacity))).toBe(1);
  await expect.poll(() => message.evaluate(el => Number(getComputedStyle(el).opacity))).toBe(1);
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.getByRole('button', { name: '登录', exact: true }).click();
  await expect(page.getByRole('heading', { name: '登录', exact: true })).toBeVisible();
  await expect(form).not.toHaveAttribute('inert');
  expect(await form.evaluate(el => parseFloat(getComputedStyle(el).transitionDuration))).toBeLessThan(0.001);
  expect(await message.evaluate(el => parseFloat(getComputedStyle(el).transitionDuration))).toBeLessThan(0.001);
});

test('独立登录演示支持主题、切换、滚动与前端校验', async ({ page }) => {
  const authRequests: string[] = [];
  page.on('request', request => { if (/\/auth\/(login|register)/.test(request.url())) authRequests.push(request.url()); });
  await page.goto('/demo/login');
  await expect(page.getByRole('heading', { name: '登录', exact: true })).toBeVisible();
  const card = page.locator('.login-demo-card');
  const initial = await card.boundingBox();
  await page.getByRole('button', { name: '注册', exact: true }).click();
  await expect(page.getByRole('heading', { name: '创建账号' })).toBeVisible();
  await expect(page.getByLabel('审核员注册密钥（仅审核员）')).toBeAttached();
  const scroll = page.locator('.login-demo-scroll');
  expect(await scroll.evaluate(el => el.scrollHeight > el.clientHeight)).toBe(true);
  await page.getByLabel('用户名').fill('ab');
  await page.getByLabel('密码', { exact: true }).fill('123456789012');
  await page.getByLabel('审核员注册密钥（仅审核员）').fill('demo');
  await page.getByRole('button', { name: '注册', exact: true }).click();
  await expect(page.getByRole('status')).toContainText('用户名须为');
  await page.getByLabel('用户名').fill('example');
  await page.getByRole('button', { name: '注册', exact: true }).click();
  await expect(page.getByRole('status')).toContainText('未创建账号');
  const after = await card.boundingBox();
  expect(after?.width).toBe(initial?.width);
  expect(after?.height).toBe(initial?.height);
  const light = await page.locator('.login-demo-overlay').evaluate(el => getComputedStyle(el).backgroundColor);
  await page.getByRole('button', { name: '切换深色模式' }).click();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await expect.poll(() => page.locator('.login-demo-overlay').evaluate(el => getComputedStyle(el).backgroundColor)).not.toBe(light);
  await page.getByRole('button', { name: '登录', exact: true }).click();
  await expect(page.getByRole('heading', { name: '登录', exact: true })).toBeVisible();
  expect(authRequests).toEqual([]);
});
