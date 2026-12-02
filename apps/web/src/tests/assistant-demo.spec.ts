import { test, expect } from '@playwright/test';

test('新建会话需要确认，取消保留内容，确认清空对话', async ({ page }) => {
  await page.route('**/api/v1/auth/me', route => route.fulfill({ json: { user: { id: 'demo', username: 'demo', role: 'enterprise', enterpriseId: null }, csrfToken: '0123456789abcdef', expiresAt: '2030-01-01T00:00:00Z' } }));
  await page.goto('/#assistant');
  const input = page.getByLabel('输入企业情况');
  await input.fill('研发费用 12 万元');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await page.getByRole('button', { name: '新建会话' }).click();
  const dialog = page.getByRole('dialog', { name: '新建会话？' });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole('button', { name: '取消' })).toBeFocused();
  await dialog.getByRole('button', { name: '取消' }).click();
  await expect(page.locator('.assistant-message.is-user')).toContainText('研发费用 12 万元');
  await input.fill('未发送内容');
  await page.getByRole('button', { name: '新建会话' }).click();
  await dialog.getByRole('button', { name: '确定' }).click();
  await expect(dialog).not.toBeVisible();
  await expect(input).toHaveValue('');
  await expect(page.locator('.assistant-message.is-user')).toHaveCount(0);
  await expect(page.getByLabel('助手正在思考')).toHaveCount(0);
  await input.fill('@惠说惠做');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect(page.getByText('请先使用页面提供的示例输入企业情况，再进行整理。')).toBeVisible();
});

test('发送消息后回到对话底部并跟随最新回复', async ({ page }) => {
  await page.route('**/api/v1/auth/me', route => route.fulfill({ json: { user: { id: 'demo', username: 'demo', role: 'enterprise', enterpriseId: null }, csrfToken: '0123456789abcdef', expiresAt: '2030-01-01T00:00:00Z' } }));
  await page.goto('/#assistant');
  const input = page.getByLabel('输入企业情况');
  const send = page.getByRole('button', { name: '发送', exact: true });
  for (let i = 0; i < 8; i++) { await input.fill(`消息${i}`); await send.click(); }
  const list = page.locator('.assistant-messages');
  await list.evaluate(element => { element.scrollTop = 0; });
  await input.fill('最新消息');
  await send.click();
  await expect.poll(() => list.evaluate(element => element.scrollHeight - element.scrollTop - element.clientHeight)).toBeLessThanOrEqual(2);
  await expect(page.getByText('最新消息')).toBeVisible();
  await expect.poll(() => list.evaluate(element => element.querySelectorAll('[aria-busy="true"]').length), { timeout: 6000 }).toBe(0);
  await expect.poll(() => list.evaluate(element => element.scrollHeight - element.scrollTop - element.clientHeight)).toBeLessThanOrEqual(2);
});

test('助手先思考再逐字回复，连续消息各自完成', async ({ page }) => {
  await page.route('**/api/v1/auth/me', route => route.fulfill({ json: { user: { id: 'demo', username: 'demo', role: 'enterprise', enterpriseId: null }, csrfToken: '0123456789abcdef', expiresAt: '2030-01-01T00:00:00Z' } }));
  await page.goto('/#assistant');
  const input = page.getByLabel('输入企业情况');
  await input.fill('研发费用 12 万元');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  const thinking = page.getByLabel('助手正在思考');
  await expect(thinking).toBeVisible();
  await expect(thinking.locator('span')).toHaveCount(3);
  await input.fill('2026年');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect(thinking).toHaveCount(2);
  const reply = page.locator('.assistant-message[aria-busy]').first();
  await expect.poll(() => reply.evaluate(element => (element.querySelector('p')?.textContent?.length ?? 0) > 0 && element.getAttribute('aria-busy') === 'true'), { timeout: 4500, intervals: [30] }).toBe(true);
  await expect(page.getByText('这笔研发费用属于哪个年度？请回复“2026年”。')).toBeVisible();
  await expect(page.getByText('已补充年度。需要整理画像时，请发送“@惠说惠做”。')).toBeVisible();
  await expect(thinking).toHaveCount(0);
});

test('输入框自适应高度，附件选择和模拟发送可用', async ({ page }) => {
  await page.route('**/api/v1/auth/me', route => route.fulfill({ json: { user: { id: 'demo', username: 'demo', role: 'enterprise', enterpriseId: null }, csrfToken: '0123456789abcdef', expiresAt: '2030-01-01T00:00:00Z' } }));
  await page.setViewportSize({ width: 375, height: 700 });
  await page.goto('/#assistant');
  await expect(page.locator('.assistant-composer-area')).toHaveCSS('position', 'sticky');
  await expect(page.locator('.assistant-composer-area .assistant-examples')).toBeVisible();
  const input = page.getByLabel('输入企业情况');
  const initialHeight = (await input.boundingBox())!.height;
  await input.fill('第一行\n第二行\n第三行');
  await expect.poll(async () => (await input.boundingBox())!.height).toBeGreaterThan(initialHeight);
  await input.fill(Array(30).fill('一行文字').join('\n'));
  await expect(input).toHaveCSS('overflow-y', 'auto');
  expect((await input.boundingBox())!.height).toBeLessThanOrEqual(160);
  await input.fill('');
  await expect.poll(async () => (await input.boundingBox())!.height).toBe(initialHeight);
  const attach = page.getByRole('button', { name: '添加文件' });
  await attach.hover();
  await expect(page.getByRole('tooltip')).toHaveText('支持 TXT、PDF 和图片文件');
  await page.locator('input[type=file]').evaluate((input: HTMLInputElement) => { const files = new DataTransfer(); files.items.add(new File(['示例'], '示例.txt')); files.items.add(new File(['pdf'], '报告.pdf')); files.items.add(new File(['image'], '图片.png', { type: 'image/png' })); files.items.add(new File(['zip'], '不支持.zip')); input.files = files.files; input.dispatchEvent(new Event('change', { bubbles: true })); });
  await expect(page.getByRole('alert')).toHaveText('仅支持 TXT、PDF 和图片文件。');
  await page.getByRole('button', { name: '移除报告.pdf' }).click();
  await expect(page.getByRole('button', { name: '移除图片.png' })).toBeVisible();
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect(page.locator('.assistant-message.is-user')).toContainText('附件（未发送）：示例.txt');
  await expect(page.locator('.assistant-message.is-user')).toContainText('图片.png');
  await expect(page.getByRole('alert')).toHaveCount(0);
  await expect(page.getByText('附件仅作界面演示，尚未发送或读取文件。')).toBeVisible();
  await expect(page.getByRole('button', { name: '移除示例.txt' })).toHaveCount(0);
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
  expect((await page.locator('.assistant-compose').boundingBox())!.y).toBeLessThan(700);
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

test('补齐后仅通过 @ 生成草稿，卡片弹窗可修改保存且可继续对话', async ({ page }) => {
  test.setTimeout(90000);
  await page.addInitScript(() => {
    const original = Element.prototype.animate;
    Element.prototype.animate = function (frames, options) {
      if (this.classList.contains('assistant-draft')) (window as any).draftMotion = [...((window as any).draftMotion || []), { frames, options }];
      return original.call(this, frames, options);
    };
  });
  const writes: string[] = [];
  page.on('request', request => { if (/\/api\/v1\//.test(request.url()) && !['GET', 'HEAD'].includes(request.method())) writes.push(request.url()); });
  await page.route('**/api/v1/auth/me', route => route.fulfill({ json: { user: { id: 'demo-test', username: 'reviewer', role: 'reviewer', enterpriseId: null }, csrfToken: '0123456789abcdef', expiresAt: '2030-01-01T00:00:00Z' } }));
  await page.goto('/#assistant');
  const send = async (text: string) => { await page.getByLabel('输入企业情况').fill(text); await page.getByRole('button', { name: '发送', exact: true }).click(); };
  await send('研发费用 12 万元');
  await expect(page.getByText('这笔研发费用属于哪个年度？请回复“2026年”。')).toBeVisible();
  await send('@惠说惠做');
  await expect(page.getByText('还需要确认研发费用的年度，请回复“2026年”。')).toBeVisible();
  await send('2026年');
  await expect(page.getByRole('button', { name: /画像草稿/ })).toHaveCount(0);
  await send('@惠说惠做');
  const card = page.getByRole('button', { name: /画像草稿/ });
  await expect(card).toHaveCount(1);
  await expect(card).toContainText('研发费用');
  await card.click();
  const dialog = page.getByRole('dialog', { name: '画像草稿' });
  await expect(dialog).toBeVisible();
  await expect.poll(() => page.evaluate(() => (window as any).draftMotion?.length)).toBe(1);
  const indexBox = await dialog.getByRole('navigation', { name: '草稿项目索引' }).boundingBox();
  const dialogBox = await dialog.boundingBox();
  expect(indexBox!.x).toBeLessThan(dialogBox!.x + dialogBox!.width / 2);
  await expect(dialog.getByLabel('研发费用建议值（元）')).toHaveValue('120000');
  await dialog.getByLabel('研发费用建议值（元）').fill('130000');
  await expect(dialog.getByText('丢弃草稿')).toHaveCount(0);
  await dialog.getByRole('button', { name: '关闭' }).click();
  await expect(dialog).not.toBeVisible();
  expect(await page.evaluate(() => (window as any).draftMotion[1].options.duration)).toBe(220);
  await send('2026 年研发费用 12 万元，营业收入 300 万元');
  await expect(page.getByRole('button', { name: /画像草稿/ })).toHaveCount(1);
  await send('@惠说惠做');
  await expect(page.getByRole('button', { name: /画像草稿/ })).toHaveCount(2);
  await page.getByRole('button', { name: /画像草稿/ }).last().click();
  await expect(dialog.getByLabel('营业收入建议值（元）')).toHaveValue('3000000');
  await page.setViewportSize({ width: 375, height: 550 });
  const index = dialog.getByRole('navigation', { name: '草稿项目索引' });
  await expect(index.getByRole('button')).toHaveCount(2);
  const revenue = index.getByRole('button', { name: '跳转到营业收入' });
  await revenue.hover();
  await expect(revenue.getByText('营业收入')).toBeVisible();
  await revenue.click();
  await expect(revenue).toHaveAttribute('aria-current', 'location');
  await expect(dialog.getByLabel('营业收入建议值（元）')).toBeInViewport();
  await expect(dialog.locator('.assistant-draft-scroll')).toHaveCSS('scrollbar-width', 'none');
  await expect(dialog.getByRole('button', { name: '关闭' })).toHaveCSS('border-radius', '50%');
  await dialog.getByRole('checkbox', { name: '营业收入' }).uncheck();
  await dialog.getByRole('button', { name: '保存', exact: true }).click();
  await expect(dialog).not.toBeVisible();
  await expect(page.getByRole('status')).toHaveText('已模拟保存 1 项');
  await expect(page.getByRole('status')).toHaveCount(0, { timeout: 4000 });
  await page.getByRole('button', { name: /画像草稿/ }).first().click();
  await expect(dialog.getByLabel('研发费用建议值（元）')).toHaveValue('130000');
  await expect(dialog.getByText('模拟原值：120000 元')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(dialog).not.toBeVisible();
  expect(writes).toEqual([]);
});

test('草稿弹窗适配窄屏与深浅主题', async ({ page }) => {
  await page.route('**/api/v1/auth/me', route => route.fulfill({ json: { user: { id: 'demo-test', username: 'reviewer', role: 'reviewer', enterpriseId: null }, csrfToken: '0123456789abcdef', expiresAt: '2030-01-01T00:00:00Z' } }));
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('/#assistant');
  await page.getByLabel('输入企业情况').fill('2026 年研发费用 12 万元，营业收入 300 万元');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await page.getByLabel('输入企业情况').fill('@惠说惠做');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  const card = page.getByRole('button', { name: /画像草稿/ });
  for (const [theme, background, stripe] of [['light', 'rgb(245, 248, 246)', 'rgb(50, 132, 82)'], ['dark', 'rgb(34, 42, 37)', 'rgb(101, 184, 131)']]) {
    await page.evaluate(value => { document.documentElement.dataset.theme = value; }, theme);
    await expect(card).toHaveCSS('background-color', background);
    await expect(card).toHaveCSS('border-left-color', stripe);
  }
  await page.getByRole('button', { name: /画像草稿/ }).click();
  for (const width of [375, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    for (const theme of ['light', 'dark']) {
      await page.evaluate(value => { document.documentElement.dataset.theme = value; }, theme);
      await expect(page.getByRole('dialog', { name: '画像草稿' })).toBeVisible();
      await expect(page.getByRole('dialog', { name: '画像草稿' })).toHaveCSS('background-color', theme === 'dark' ? 'rgb(32, 32, 32)' : 'rgb(255, 255, 255)');
      await expect(page.getByRole('button', { name: '跳转到研发费用' })).toHaveCSS('background-color', 'rgba(0, 0, 0, 0)');
      await expect(page.getByLabel('研发费用建议值（元）')).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      await page.screenshot({ path: `test-results/draft-${width}-${theme}.png` });
    }
  }
});
