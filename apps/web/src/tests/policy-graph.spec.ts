import { expect, test } from '@playwright/test';

for (const theme of ['light', 'dark']) test(`只读政策画板和详情：${theme}`, async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.addInitScript(value => localStorage.setItem('huice-theme', value), theme);
  const id = '11111111-1111-4111-8111-111111111111';
  const condition = '这是一条需要完整显示的很长政策条件，研发活动证明材料需要经过人工核实。';
  const ref = { sourceId: id, sourceUrl: 'https://www.gov.cn/', sourceVersion: 'v1', page: 1, section: '第一条', quote: '合成政策原文', textHash: 'hash' };
  const detail = { id, title: '合成政策', issuer: '测试机构', region: 'CN', type: 'grant', version: 'v1', status: 'published', effectiveFrom: '2026-01-01', effectiveTo: null, applicationWindow: null, sourceUrl: 'https://www.gov.cn/', criteria: [{ id: 'c', title: '企业条件', expression: { op: 'and', children: [{ op: 'manual_review', reason: condition }, { op: 'not', child: { op: 'manual_review', reason: '排除事项' } }] }, sourceSpans: [ref] }], outcomes: [{ outcomeId: 'o', title: '资金待遇', description: '合成待遇说明', outcomeType: 'funding', when: { all: ['c'], any: [], none: [] }, sourceSpans: [ref] }] };
  await page.route('**/api/v1/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/auth/me')) return route.fulfill({ json: { user: { id: 'u', username: 'reviewer', role: 'reviewer', enterpriseId: null }, csrfToken: '0123456789abcdef', expiresAt: '2030-01-01T00:00:00Z' } });
    if (path.endsWith('/policies')) return route.fulfill({ json: { items: [detail], nextCursor: null } });
    if (path.endsWith(`/policies/${id}`)) return route.fulfill({ json: detail });
    return route.abort();
  });
  await page.goto('/#opportunities'); await page.getByRole('button', { name: '查看详情' }).click();
  const canvas = page.getByLabel('政策逻辑节点画板');
  await expect(canvas.locator('.react-flow__node')).toHaveCount(7);
  await expect(canvas.getByText('AND', { exact: true })).toHaveCount(2);
  await expect(canvas.getByText('NOT', { exact: true })).toHaveCount(1);
  const button = canvas.getByRole('button', { name: new RegExp(condition) });
  await button.focus(); await expect(button.getByRole('tooltip')).toBeVisible(); await expect(button.getByRole('tooltip')).toContainText(condition);
  const rect = await button.boundingBox(); expect(rect).not.toBeNull();
  const before = await button.evaluate(el => el.closest('.react-flow__node')?.getAttribute('style'));
  await page.mouse.move(rect!.x + rect!.width / 2, rect!.y + rect!.height / 2); await page.mouse.down(); await page.mouse.move(rect!.x + 70, rect!.y + 30); await page.mouse.up();
  expect(await button.evaluate(el => el.closest('.react-flow__node')?.getAttribute('style'))).toBe(before);
  await button.click(); const panel = page.getByRole('complementary', { name: '节点详情' }); await expect(panel).toContainText(condition); await expect(panel).toContainText('合成政策原文');
  await canvas.getByRole('button', { name: '资金待遇，查看详情' }).click(); await expect(panel).toContainText('合成待遇说明');
  await expect(panel.getByRole('link', { name: '官方原文' })).toHaveAttribute('href', 'https://www.gov.cn/');
  await panel.getByRole('button', { name: '关闭节点详情' }).click(); await expect(panel).toHaveCount(0);
  await expect(canvas.locator('.react-flow__controls')).toBeVisible();
  await page.getByRole('region', { name: '资格逻辑树' }).screenshot({ path: `test-results/policy-graph-${theme}.png` });
});
