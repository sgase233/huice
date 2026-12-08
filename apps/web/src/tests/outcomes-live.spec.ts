import { expect, test } from '@playwright/test';
declare const process: { env: Record<string, string | undefined> };

test('隔离真实后端：SSE 阶段与待遇条件和判断结果一致', async ({ page }) => {
  test.skip(process.env.HUICE_OUTCOMES_LIVE !== '1', '需要隔离测试库中的合成待遇政策');
  const username = `tree.${Date.now().toString(36)}`;
  const password = 'synthetic-pass-12345';
  const period = { startDate: '2026-01-01', endDate: '2026-12-31' };
  const origin = { Origin: 'http://127.0.0.1:5173' };
  const registered = await page.request.post('http://127.0.0.1:8000/api/v1/auth/register', { headers: origin, data: { username, password, enterprise: { nameSynthetic: '合成待遇测试企业', period, facts: [
    { key: 'region', value: '440300', unit: 'code', period, source: 'user_input' },
    { key: 'industry', value: 'C39', unit: 'code', period, source: 'user_input' },
    { key: 'taxableIncome', value: null, unit: 'CNY', period, source: 'user_input' },
  ] } } });
  expect(registered.status()).toBe(201);
  const login = await page.request.post('http://127.0.0.1:8000/api/v1/auth/login', { headers: origin, data: { username, password } });
  expect(login.status()).toBe(200);
  await page.addInitScript(() => {
    const Original = window.EventSource;
    (window as any).actualAgentEvents = [];
    (window as any).readyChannel = false;
    window.EventSource = class extends Original {
      constructor(url: string | URL, options?: EventSourceInit) { super(url, options); this.addEventListener('ready', () => { (window as any).readyChannel = true; }); this.addEventListener('agent', e => (window as any).actualAgentEvents.push(JSON.parse((e as MessageEvent).data))); }
    };
  });
  await page.goto('/#opportunities');
  await expect.poll(() => page.evaluate(() => (window as any).readyChannel)).toBe(true);
  const card = page.locator('article').filter({ hasText: '合成联调：待遇逻辑树' });
  await expect(card).toBeVisible(); await card.getByRole('checkbox').check();
  const response = page.waitForResponse(response => response.url().endsWith('/assessment-runs') && response.request().method() === 'POST');
  await page.getByRole('button', { name: '分析所选政策' }).click();
  const apiResponse = await response;
  expect(apiResponse.status()).toBe(200);
  const operation = apiResponse.request().headers()['x-operation-id'];
  expect(operation).toBeTruthy();
  const data = await apiResponse.json();
  expect(data.assessments[0].outcomes[0].status).toBe('insufficient_evidence');
  expect(data.assessments[0].outcomes[0].policyAmount).toBe('10000');
  await expect.poll(() => page.evaluate(id => (window as any).actualAgentEvents.some((event: any) => event.operationId === id && event.stage === 'evaluation'), operation)).toBe(true);
  await card.getByRole('button', { name: '查看详情' }).click();
  const tree = page.getByRole('region', { name: '资格逻辑树' });
  await tree.getByRole('button', { name: '合成资金待遇，查看详情' }).click();
  await expect(tree).toContainText('合成资金待遇');
  await expect(tree).toContainText('合成所得额门槛');
  await expect(tree).toContainText('还缺资料');
  await expect(tree).toContainText('政策标准金额：10000 元');
  await expect(tree).toContainText('政策上限：20000 元');
  await expect(tree).toContainText('不是企业实际可得金额');
});
