import { expect, test } from '@playwright/test';

const settings = { enabled: true, sourceUrls: ['https://www.gov.cn/'], intervalMinutes: 1440, timeZone: 'Asia/Shanghai', nextRunAt: null, limits: { minIntervalMinutes: 360, maxIntervalMinutes: 43200, maxSourceUrls: 20 } };
const user = { user: { id: 'r', username: 'reviewer', role: 'reviewer', enterpriseId: null }, csrfToken: '0123456789abcdef', expiresAt: '2030-01-01T00:00:00Z' };

for (const response of ['accepted', 'limited'] as const) {
  test(`立即抓取的${response === 'accepted' ? '受理' : '限频'}状态与冷却倒计时`, async ({ page }) => {
    let posts = 0;
    await page.clock.install();
    await page.route('**/api/v1/auth/me', route => route.fulfill({ json: user }));
    await page.route('**/api/v1/admin/discovery/settings', route => route.fulfill({ headers: { ETag: '"r1"' }, json: settings }));
    await page.route('**/api/v1/admin/discovery/runs', route => {
      posts++;
      expect(route.request().method()).toBe('POST');
      expect(route.request().headers()['x-csrf-token']).toBe('0123456789abcdef');
      expect(route.request().postData()).toBeNull();
      if (response === 'limited') return route.fulfill({ status: 429, json: { error: { code: 'RATE_LIMITED', message: '手动抓取过于频繁', details: { retryAfterSeconds: 420 } }, traceId: 'test' } });
      return route.fulfill({ status: 202, json: { runId: '44444444-4444-4444-8444-444444444444', status: 'started', trigger: 'api', nextAllowedAt: new Date(Date.now() + 600000).toISOString() } });
    });
    await page.goto('/#admin');
    await page.getByRole('button', { name: '读取发现设置' }).click();
    const modal = page.getByRole('dialog', { name: '发现设置' });
    const button = modal.getByRole('button', { name: '立即抓取' });
    await expect(button).toBeEnabled();
    await button.click();
    await expect(button).toBeDisabled();
    await modal.locator('.discovery-trigger-wrap').focus();
    await expect(modal.getByRole('tooltip')).toContainText('下次可抓取');
    await expect(modal.getByRole('tooltip')).toContainText(response === 'limited' ? '7 分钟后' : '10 分钟后');
    if (response === 'accepted') await expect(modal.getByRole('status')).toContainText('已受理抓取请求');
    expect(posts).toBe(1);
    await page.reload();
    await page.getByRole('button', { name: '读取发现设置' }).click();
    await expect(page.getByRole('button', { name: '立即抓取' })).toBeDisabled();
    expect(posts).toBe(1);
    await page.clock.fastForward(response === 'limited' ? 421000 : 601000);
    await expect(page.getByRole('button', { name: '立即抓取' })).toBeEnabled();
  });
}

test('未启用发现时不能立即抓取', async ({ page }) => {
  await page.route('**/api/v1/auth/me', route => route.fulfill({ json: user }));
  await page.route('**/api/v1/admin/discovery/settings', route => route.fulfill({ headers: { ETag: '"r1"' }, json: { ...settings, enabled: false } }));
  await page.goto('/#admin');
  await page.getByRole('button', { name: '读取发现设置' }).click();
  await expect(page.getByRole('button', { name: '立即抓取' })).toBeDisabled();
  await page.locator('.discovery-trigger-wrap').focus();
  await expect(page.getByRole('tooltip')).toContainText('请先启用并保存');
});


test('正在运行或请求失败时不会伪装成已受理', async ({ page }) => {
  await page.route('**/api/v1/auth/me', route => route.fulfill({ json: user }));
  await page.route('**/api/v1/admin/discovery/settings', route => route.fulfill({ headers: { ETag: '"r1"' }, json: settings }));
  await page.route('**/api/v1/admin/discovery/runs', route => route.fulfill({ status: 409, json: { error: { code: 'RUN_IN_PROGRESS', message: '已有一轮抓取正在运行，请等待它结束。', details: {} }, traceId: 'test' } }));
  await page.goto('/#admin');
  await page.getByRole('button', { name: '切换深色模式' }).click();
  await page.getByRole('button', { name: '读取发现设置' }).click();
  const modal = page.getByRole('dialog', { name: '发现设置' });
  await modal.getByRole('button', { name: '立即抓取' }).click();
  await expect(modal.getByRole('alert')).toContainText('已有一轮抓取正在运行');
  await expect(modal.getByRole('button', { name: '立即抓取' })).toBeEnabled();
  await expect(modal.getByRole('status')).toHaveCount(0);
});
