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
  const card = page.locator('.progress-slot:not(.is-leaving) .workbench-progress-card');
  await page.setViewportSize({ width: 375, height: 800 });
  for (const [index, stage] of ['ingestion', 'extraction', 'profile', 'explanation'].entries()) {
    await page.evaluate(({ id, sequence, stage }) => (window as any).fakeEvents.instance.emit('agent', { operationId: id, sequence, stage, state: 'started', index: 123456789, total: 123456789 }), { id: operation, sequence: index + 3, stage });
    const icon = card.locator(`.agent-activity--${stage}`);
    await expect(icon).toBeVisible();
    const alignment = await card.evaluate(element => { const cardBox = element.getBoundingClientRect(); const iconBox = element.querySelector('svg')!.getBoundingClientRect(); return Math.abs(cardBox.top + cardBox.height / 2 - (iconBox.top + iconBox.height / 2)); });
    expect(alignment).toBeLessThan(1);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
    if (stage === 'profile') {
      const opacity = await icon.locator('.agent-person-back').evaluate(element => (element.getAnimations()[0].effect as KeyframeEffect).getKeyframes().map(frame => frame.opacity));
      expect(opacity).toContain('0');
      expect(opacity).toContain('1');
    }
    await expect(icon).toHaveCSS('color', 'rgb(238, 238, 238)');
    await card.screenshot({ path: `test-results/agent-${stage}-dark.png`, animations: 'disabled' });
  }
  await card.locator('.agent-pencil').evaluate(element => { (window as any).pencil = element; (window as any).pencilAnimation = element.getAnimations()[0]; });
  await page.evaluate(id => (window as any).fakeEvents.instance.emit('agent', { operationId: id, sequence: 7, stage: 'explanation', state: 'completed', index: 1, total: 2 }), operation);
  await expect(card).toContainText('已完成第 1 项政策，共 2 项');
  await expect(card).not.toHaveClass(/is-success/);
  expect(await card.locator('.agent-pencil').evaluate(element => element === (window as any).pencil && element.getAnimations()[0] === (window as any).pencilAnimation)).toBe(true);
  await page.evaluate(id => (window as any).fakeEvents.instance.emit('agent', { operationId: id, sequence: 8, stage: 'explanation', state: 'started', index: 2, total: 2 }), operation);
  await expect(card).toContainText('正在处理第 2 项政策，共 2 项');
  await page.evaluate(id => (window as any).fakeEvents.instance.emit('agent', { operationId: id, sequence: 9, stage: 'explanation', state: 'failed', index: 2, total: 2 }), operation);
  await expect(card).toHaveClass(/is-failure/);
  await expect(card.locator('.progress-result path')).toHaveCount(2);
  await page.evaluate(id => (window as any).fakeEvents.instance.emit('agent', { operationId: id, sequence: 10, stage: 'explanation', state: 'started', index: 2, total: 2 }), operation);
  await expect(card.locator('.agent-pencil')).toBeVisible();
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await expect(card.locator('.agent-pencil')).toHaveCSS('animation-name', 'none');
  await page.evaluate(() => { document.documentElement.dataset.theme = 'light'; });
  await expect(card.locator('.agent-activity')).toHaveCSS('color', 'rgb(23, 23, 23)');
  await page.evaluate(id => (window as any).fakeEvents.instance.emit('agent', { operationId: id, sequence: 11, stage: 'evaluation', state: 'started', index: { invalid: true }, total: 1 }), operation);
  await expect(page.getByLabel('工作台处理进度')).toContainText('政策解释智能体');
  await page.evaluate(id => (window as any).fakeEvents.instance.emit('agent', { operationId: id, sequence: 11, stage: 'evaluation', state: 'started', index: 1, total: 2 }), operation);
  await expect(page.getByLabel('工作台处理进度')).toContainText('正在处理第 1 项政策，共 2 项');
  await page.emulateMedia({ reducedMotion: 'no-preference' });
  const width = await card.evaluate(element => element.getBoundingClientRect().width);
  await page.evaluate(id => (window as any).fakeEvents.instance.emit('agent', { operationId: id, sequence: 12, stage: 'evaluation', state: 'completed' }), operation);
  await expect(card).toHaveClass(/is-success/);
  await expect(card.locator('.progress-result path')).toHaveCount(1);
  expect(await card.evaluate(element => element.getBoundingClientRect().width)).toBeCloseTo(width, 0);
  await card.evaluate(element => { (window as any).endingCard = element; });
  await page.waitForTimeout(1800);
  const opacityBefore = await card.evaluate(element => Number(getComputedStyle(element).opacity));
  expect(opacityBefore).toBeLessThan(1);
  await page.evaluate(id => (window as any).fakeEvents.instance.emit('agent', { operationId: id, sequence: 13, stage: 'profile', state: 'started' }), operation);
  const leaving = page.locator('.progress-slot.is-leaving .workbench-progress-card');
  await expect(leaving).toBeVisible();
  expect(await leaving.evaluate(element => element === (window as any).endingCard)).toBe(true);
  expect(await leaving.evaluate(element => Number(getComputedStyle(element).opacity))).toBeLessThanOrEqual(opacityBefore);
  await expect(leaving).toHaveCount(0, { timeout: 4000 });
  await page.evaluate(id => (window as any).fakeEvents.instance.emit('agent', { operationId: id, sequence: 14, stage: 'profile', state: 'completed' }), operation);
  await expect(card).toHaveClass(/is-success/);
  await page.evaluate(() => (window as any).fakeEvents.instance.onerror());
  await expect(card).toContainText('进度连接中断，请以操作结果为准');
  await expect(card).not.toHaveClass(/is-success/);
  await expect(card.locator('.agent-activity')).not.toHaveClass(/is-active/);
  release();
  await expect(page.getByText('已保存合成企业：合成企业 A')).toBeVisible();
  await expect(page.getByLabel('工作台处理进度')).toContainText('已完成');
  await page.evaluate(id => (window as any).fakeEvents.instance.emit('agent', { operationId: id, sequence: 99, stage: 'profile', state: 'started' }), operation);
  await expect(page.getByLabel('工作台处理进度')).not.toContainText('正在整理企业画像');
});
