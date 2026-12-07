import { expect, test } from '@playwright/test';

test('真实事件驱动状态卡，请求完成及断线不阻断业务', async ({ page }) => {
  await page.addInitScript(() => {
    class FakeEvents extends EventTarget {
      static instance: FakeEvents;
      onerror: (() => void) | null = null;
      constructor() { super(); FakeEvents.instance = this; }
      close() {}
      emit(name: string, data: object) { this.dispatchEvent(new MessageEvent(name, { data: JSON.stringify(data) })); }
    }
    Object.assign(window, { EventSource: FakeEvents, fakeEvents: FakeEvents });
  });
  await page.route('**/api/v1/auth/me', route => route.fulfill({ json: { user: { id: 'user-1', username: 'test', role: 'enterprise', enterpriseId: null }, csrfToken: '0123456789abcdef', expiresAt: '2030-01-01T00:00:00Z' } }));
  let operation = '';
  let release!: () => void;
  const pending = new Promise<void>(resolve => { release = resolve; });
  await page.route('**/api/v1/enterprises', async route => {
    if (route.request().method() !== 'POST') return route.abort();
    operation = route.request().headers()['x-operation-id'];
    expect(route.request().headers()['x-workbench-channel']).toBe('11111111-1111-4111-8111-111111111111');
    await pending;
    const body = route.request().postDataJSON();
    await route.fulfill({ json: { ...body, id: '11111111-1111-4111-8111-111111111112', factVersion: 'abc', facts: body.facts }, headers: { ETag: '"abc"' } });
  });
  await page.goto('/#enterprise');
  await page.waitForFunction(() => !!(window as any).fakeEvents?.instance);
  await page.evaluate(() => (window as any).fakeEvents.instance.emit('ready', { channelId: '11111111-1111-4111-8111-111111111111' }));
  await page.getByRole('button', { name: '保存当前样本' }).click();
  await expect.poll(() => operation).not.toBe('');
  await page.evaluate(id => (window as any).fakeEvents.instance.emit('agent', { operationId: id, sequence: 2, stage: 'profile', state: 'started', occurredAt: '2026-12-07T00:00:00Z' }), operation);
  await expect(page.getByLabel('工作台处理进度')).toContainText('企业画像智能体 · 正在整理企业画像');
  await page.getByLabel('工作台处理进度').screenshot({ path: 'test-results/workbench-light.png' });
  await page.evaluate(() => { document.documentElement.dataset.theme = 'dark'; });
  await page.getByLabel('工作台处理进度').screenshot({ path: 'test-results/workbench-dark.png' });
  await page.evaluate(id => (window as any).fakeEvents.instance.emit('agent', { operationId: id, sequence: 1, stage: 'ingestion', state: 'started', occurredAt: '2026-12-07T00:00:00Z' }), operation);
  await expect(page.getByLabel('工作台处理进度')).not.toContainText('政策采集智能体');
  await page.evaluate(id => (window as any).fakeEvents.instance.emit('agent', { operationId: id, sequence: 3, stage: 'evaluation', state: 'started', index: { invalid: true }, total: 1 }), operation);
  await expect(page.getByLabel('工作台处理进度')).toContainText('企业画像智能体');
  await page.evaluate(id => (window as any).fakeEvents.instance.emit('agent', { operationId: id, sequence: 3, stage: 'evaluation', state: 'started', index: 1, total: 2 }), operation);
  await expect(page.getByLabel('工作台处理进度')).toContainText('正在处理第 1 项政策，共 2 项');
  await page.evaluate(() => (window as any).fakeEvents.instance.onerror());
  release();
  await expect(page.getByText('已保存合成企业：合成企业 A')).toBeVisible();
  await expect(page.getByLabel('工作台处理进度')).toContainText('已完成');
});
