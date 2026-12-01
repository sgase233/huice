import { test, expect } from '@playwright/test';

test('输入区聚焦无边框提示，圆形箭头发送按钮保留动效', async ({ page }) => {
  await page.route('**/api/v1/auth/me', route => route.fulfill({ json: { user: { id: 'demo-test', username: 'demo', role: 'enterprise', enterpriseId: null }, csrfToken: '0123456789abcdef', expiresAt: '2030-01-01T00:00:00Z' } }));
  await page.goto('/#assistant');
  const input = page.getByLabel('输入企业情况');
  const form = page.locator('.assistant-compose');
  const button = page.getByRole('button', { name: '发送', exact: true });
  for (const theme of ['light', 'dark']) {
    await page.evaluate(value => { document.documentElement.dataset.theme = value; }, theme);
    await input.blur();
    const border = await form.evaluate(element => getComputedStyle(element).borderColor);
    await input.focus();
    await expect(input).toHaveCSS('box-shadow', 'none');
    await expect(input).toHaveCSS('outline-style', 'none');
    await expect(form).toHaveCSS('border-color', border);
    await expect(form).toHaveCSS('outline-style', 'none');
  }
  await expect(page.getByText('Enter 发送 · Shift + Enter 换行')).toHaveCount(0);
  await expect(button).toHaveCSS('border-radius', '50%');
  await expect(button.locator('svg')).toBeVisible();
  await input.fill('测试');
  await button.dispatchEvent('pointerdown', { button: 0, clientX: 5, clientY: 5, pointerType: 'mouse' });
  await expect(button).toHaveClass(/is-rippling/);
  await expect(button).toHaveCSS('transition-property', /scale/);
  await button.click();
  await expect(page.locator('.assistant-message.is-user')).toContainText('测试');
});

test('助手演示模拟追问、选择保存和丢弃，且不写入真实画像', async ({ page }) => {
  const writes: string[] = [];
  page.on('request', request => { if (/\/api\/v1\//.test(request.url()) && !['GET', 'HEAD'].includes(request.method())) writes.push(request.url()); });
  await page.route('**/api/v1/auth/me', route => route.fulfill({ json: { user: { id: 'demo-test', username: 'reviewer', role: 'reviewer', enterpriseId: null }, csrfToken: '0123456789abcdef', expiresAt: '2030-01-01T00:00:00Z' } }));
  await page.goto('/#enterprise');
  const nav = page.getByRole('navigation', { name: '主导航' });
  await nav.getByRole('button', { name: '惠说惠做' }).click();
  await expect(page.getByText('模拟体验')).toBeVisible();
  await expect(page.getByText('输入企业情况', { exact: true })).toHaveCount(0);
  await page.locator('.assistant-compose').click({ position: { x: 5, y: 5 } });
  await expect(page.getByLabel('输入企业情况')).toBeFocused();
  await page.getByRole('button', { name: '研发费用 12 万元', exact: true }).click();
  await expect(page.getByLabel('输入企业情况')).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(page.getByText('这笔研发费用属于哪个年度？请回复“2026年”。')).toBeVisible();
  await page.getByLabel('输入企业情况').fill('2026年');
  await page.getByRole('button', { name: '发送' }).click();
  await expect(page.getByLabel('研发费用建议值（元）')).toHaveValue('120000');
  await page.getByRole('button', { name: '丢弃草稿' }).click();
  await page.getByRole('button', { name: '2026 年研发费用 12 万元，营业收入 300 万元', exact: true }).click();
  await page.getByRole('button', { name: '发送' }).click();
  await page.getByLabel('研发费用建议值（元）').fill('130000');
  await page.getByRole('checkbox', { name: '营业收入' }).uncheck();
  await page.getByRole('button', { name: '模拟保存 1 项' }).click();
  await expect(page.getByRole('status')).toContainText('真实企业画像未改变');
  await page.getByRole('button', { name: '@惠说惠做' }).click();
  await page.getByRole('button', { name: '发送' }).click();
  await expect(page.getByText('模拟原值：130000 元')).toBeVisible();
  await expect(page.getByText('模拟原值：2500000 元')).toBeVisible();
  await page.getByRole('button', { name: '丢弃草稿' }).click();
  await nav.getByRole('button', { name: '收起侧边栏' }).click();
  await nav.getByRole('button', { name: '企业画像' }).click();
  await nav.getByRole('button', { name: '惠说惠做' }).click();
  await expect(page.getByRole('region', { name: '助手对话' })).toBeVisible();
  await expect(page.getByRole('complementary', { name: '画像草稿' })).toHaveCount(0);
  expect(writes).toEqual([]);
});

test('助手演示支持窄屏、深浅主题及减少动态效果', async ({ page }) => {
  await page.route('**/api/v1/auth/me', route => route.fulfill({ json: { user: { id: 'demo-test', username: 'reviewer', role: 'reviewer', enterpriseId: null }, csrfToken: '0123456789abcdef', expiresAt: '2030-01-01T00:00:00Z' } }));
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('/#assistant');
  await page.getByRole('button', { name: '2026 年研发费用 12 万元，营业收入 300 万元', exact: true }).click();
  await page.getByRole('button', { name: '发送' }).click();
  for (const width of [375, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    for (const theme of ['light', 'dark']) {
      await page.evaluate(value => { document.documentElement.dataset.theme = value; }, theme);
      await expect(page.getByRole('region', { name: '助手对话' })).toBeVisible();
      await expect(page.getByLabel('研发费用建议值（元）')).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      await page.screenshot({ path: `test-results/assistant-${width}-${theme}.png`, fullPage: true });
    }
  }
});
