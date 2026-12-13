import { test, expect, type Page } from '@playwright/test';

const enterprise = { id: 'enterprise-1', nameSynthetic: '测试企业', period: { startDate: '2026-01-01', endDate: '2026-12-31' }, factVersion: 'v1', facts: [] };
const draft = { key: 'industry', label: '行业', value: 'C', unit: 'code', unitLabel: '代码', period: { startDate: '2026-01-01', endDate: '2026-12-31' }, currentValue: null, evidence: [{ messageId: null, fileId: 'file-1', page: 1, quote: '制造业' }] };
async function setup(page: Page, history: object[] = []) {
  await page.route('**/api/v1/auth/me', route => route.fulfill({ json: { user: { id: 'demo', username: 'demo', role: 'enterprise', enterpriseId: 'enterprise-1' }, csrfToken: '0123456789abcdef', expiresAt: '2030-01-01T00:00:00Z' } }));
  await page.route('**/api/v1/enterprises/enterprise-1', route => route.fulfill({ json: enterprise, headers: { ETag: '"etag"' } }));
  await page.route('**/api/v1/assistant/session', route => route.fulfill({ json: { messages: history } }));
  await page.route('**/api/v1/assistant/session/reset', route => route.fulfill({ status: 204 }));
  await page.route('**/api/v1/assistant/files', route => route.fulfill({ json: { fileId: 'file-1', name: '材料.txt', warnings: [] } }));
  await page.route('**/api/v1/assistant/messages', route => { const body = route.request().postDataJSON(); return route.fulfill({ json: body.text === '@惠说惠做' ? { kind: 'profile_draft', text: '已整理草稿', items: [draft] } : { kind: 'reply', text: '已收到', items: [] } }); });
  await page.route('**/api/v1/enterprises/enterprise-1/facts', route => route.fulfill({ json: { enterprise, applied: [] }, headers: { ETag: '"new"' } }));
}

test.beforeEach(async ({ page }) => { await setup(page); });

test('恢复的历史消息立即显示，重置会话调用服务端', async ({ page }) => {
  await setup(page, [{ id: 'm1', role: 'assistant', text: '历史回复', attachments: [] }]);
  await page.goto('/#assistant');
  await expect(page.getByText('历史回复')).toBeVisible();
  await expect(page.getByLabel('助手正在思考')).toHaveCount(0);
  await page.getByRole('button', { name: '新建会话' }).click();
  const dialog = page.getByRole('dialog', { name: '新建会话？' });
  await dialog.getByRole('button', { name: '取消' }).click();
  await expect(page.getByText('历史回复')).toBeVisible();
  await page.getByRole('button', { name: '新建会话' }).click();
  const reset = page.waitForRequest(request => request.url().endsWith('/assistant/session/reset') && request.method() === 'POST');
  await dialog.getByRole('button', { name: '确定' }).click();
  await reset;
  await expect(page.getByText('历史回复')).toHaveCount(0);
});

test('等待回复时禁止修改输入，完成后恢复', async ({ page }) => {
  let release!: () => void;
  const gate = new Promise<void>(resolve => { release = resolve; });
  await page.route('**/api/v1/assistant/messages', async route => { await gate; await route.fulfill({ json: { kind: 'reply', text: '收到', items: [] } }); });
  await page.goto('/#assistant');
  const input = page.getByLabel('输入企业情况');
  await input.fill('第一条');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect(input).toBeDisabled();
  await expect(page.getByText('正在处理，请稍候…')).toBeVisible();
  release();
  await expect(input).toBeEnabled();
  await expect(page.locator('.assistant-message.is-user')).toContainText('第一条');
  await input.fill('下一条');
  await expect(input).toHaveValue('下一条');
});

test('超过五个附件时回车不会上传', async ({ page }) => {
  let uploads = 0;
  page.on('request', request => { if (request.url().endsWith('/assistant/files')) uploads++; });
  await page.goto('/#assistant');
  await page.locator('input[type=file]').evaluate((input: HTMLInputElement) => { const files = new DataTransfer(); for (let i = 0; i < 6; i++) files.items.add(new File(['a'], `${i}.txt`)); input.files = files.files; input.dispatchEvent(new Event('change', { bubbles: true })); });
  await expect(page.getByText('每次最多发送 5 个文件。')).toBeVisible();
  await page.getByLabel('输入企业情况').fill('测试');
  await page.getByLabel('输入企业情况').press('Enter');
  await expect(page.getByRole('button', { name: '发送', exact: true })).toBeDisabled();
  expect(uploads).toBe(0);
});

test('上传、整理和批量保存使用服务端数据及文件名称', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('/#assistant');
  await page.locator('input[type=file]').evaluate((input: HTMLInputElement) => { const files = new DataTransfer(); files.items.add(new File(['制造业'], '材料.txt')); input.files = files.files; input.dispatchEvent(new Event('change', { bubbles: true })); });
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect(page.locator('.assistant-message.is-user')).toContainText('材料.txt');
  const input = page.getByLabel('输入企业情况');
  await input.fill('@惠说惠做');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await page.getByRole('button', { name: /画像草稿/ }).click();
  const dialog = page.getByRole('dialog', { name: '画像草稿' });
  await dialog.getByText('查看来源').click();
  await expect(dialog.getByText('文件 材料.txt 第 1 页：制造业')).toBeVisible();
  const request = page.waitForRequest(r => r.url().endsWith('/enterprise-1/facts') && r.method() === 'PATCH');
  await dialog.getByRole('button', { name: '保存', exact: true }).click();
  const body = (await request).postDataJSON();
  expect(body.items[0]).toMatchObject({ key: 'industry', value: 'C', source: 'user_input' });
  await expect(page.getByText('已保存 1 项')).toBeVisible();
});

test('历史附件的文件名用于新草稿来源', async ({ page }) => {
  await setup(page, [{ id: 'm1', role: 'user', text: '资料', attachments: [{ fileId: 'file-1', name: '历史材料.txt' }] }]);
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('/#assistant');
  await page.getByLabel('输入企业情况').fill('@惠说惠做');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await page.getByRole('button', { name: /画像草稿/ }).click();
  await page.getByText('查看来源').click();
  await expect(page.getByText('文件 历史材料.txt 第 1 页：制造业')).toBeVisible();
});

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



test('草稿卡片和弹窗适配深浅主题及窄屏', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('/#assistant');
  await page.getByLabel('输入企业情况').fill('@惠说惠做');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  const card = page.getByRole('button', { name: /画像草稿/ });
  for (const [theme, background, stripe] of [['light', 'rgb(245, 248, 246)', 'rgb(50, 132, 82)'], ['dark', 'rgb(34, 42, 37)', 'rgb(101, 184, 131)']]) {
    await page.evaluate(value => { document.documentElement.dataset.theme = value; }, theme);
    await expect(card).toHaveCSS('background-color', background);
    await expect(card).toHaveCSS('border-left-color', stripe);
  }
  await card.click();
  const dialog = page.getByRole('dialog', { name: '画像草稿' });
  for (const width of [375, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    for (const theme of ['light', 'dark']) {
      await page.evaluate(value => { document.documentElement.dataset.theme = value; }, theme);
      await expect(dialog).toHaveCSS('background-color', theme === 'dark' ? 'rgb(32, 32, 32)' : 'rgb(255, 255, 255)');
      await expect(dialog.getByLabel('行业建议值')).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    }
  }
});

test('输入框随内容增长并在发送后回到对话底部', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('/#assistant');
  const input = page.getByLabel('输入企业情况');
  const initial = (await input.boundingBox())!.height;
  await input.fill('第一行\n第二行\n第三行');
  await expect.poll(async () => (await input.boundingBox())!.height).toBeGreaterThan(initial);
  for (let i = 0; i < 8; i++) { await input.fill(`消息${i}`); await page.getByRole('button', { name: '发送', exact: true }).click(); }
  const list = page.locator('.assistant-messages');
  await list.evaluate(element => { element.scrollTop = 0; });
  await input.fill('最新消息');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect(page.getByText('最新消息')).toBeVisible();
  await expect.poll(() => list.evaluate(element => element.scrollHeight - element.scrollTop - element.clientHeight)).toBeLessThanOrEqual(2);
});
