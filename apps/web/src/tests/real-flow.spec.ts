import { expect, test } from '@playwright/test';

// These legacy workflow tests use an unbound reviewer session; endpoint fixtures below remain synthetic.
test.beforeEach(async ({ page }) => {
  await page.route('**/api/v1/auth/me', route => route.fulfill({ json: { user: { id: 'reviewer-test', username: 'reviewer', role: 'reviewer', enterpriseId: null }, csrfToken: '0123456789abcdef', expiresAt: '2030-01-01T00:00:00Z' } }));
});

const id = '11111111-1111-4111-8111-111111111111';
const pid = '22222222-2222-4222-8222-222222222222';
const rid = '33333333-3333-4333-8333-333333333333';
const period = { startDate: '2026-01-01', endDate: '2026-12-31' };
const policy = { id: pid, title: '已审合成政策', type: 'tax', issuer: '测试机构', region: 'CN', version: 'v1', status: 'published', effectiveFrom: '2026-01-01', effectiveTo: null, applicationWindow: null, sourceUrl: 'https://www.gov.cn/' };
const ref = { policyId: pid, sourceId: id, sourceUrl: 'https://www.gov.cn/', sourceVersion: 'v1', page: 1, section: '第一条', quote: '测试原文', textHash: 'hash' };
const assessment = { policyId: pid, result: 'not_satisfied', validity: 'stale', staleReasons: [{ code: 'fact_changed', message: '事实已变化', changedCriterionIds: [], changedFactRefs: [] }], criteriaResults: [{ criterionId: id, result: 'not_satisfied', reason: '行业排除', factRefs: [{ key: 'industry', period }], evidenceRefs: [ref], calculation: null }], missingFacts: [], nextQuestion: null, validUntil: null, preparation: {}, explanation: '测试解释', explanationMode: 'fixture', warnings: [] };
const run = { id: rid, enterpriseId: id, period, asOf: '2026-10-30T00:00:00Z', createdAt: '2026-10-30T00:00:00Z', policyVersionMap: { [pid]: 'v1' }, factVersion: 'abc', ruleVersion: 'v1', supersedesRunId: null, assessments: [assessment] };

test('跳到主要内容不会退出工作台', async ({ page }) => {
  await page.goto('/#enterprise');
  await expect(page.getByRole('link', { name: '跳到主要内容' })).toBeAttached();
  await page.keyboard.press('Tab');
  await expect(page.getByRole('link', { name: '跳到主要内容' })).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(/#real-main$/);
  await expect(page.getByRole('heading', { name: '先把企业情况说清楚' })).toBeVisible();
  await expect(page.getByRole('navigation', { name: '主导航' })).toBeVisible();
});

test('真实模式通过 API 创建画像、分析并按快照版本读取证据', async ({ page }) => {
  let enterprise: object = {};
  let detailUrl = '';
  await page.route('**/api/v1/**', async route => {
    if (new URL(route.request().url()).pathname.endsWith('/auth/me')) return route.fallback();
    const request = route.request(); const url = new URL(request.url());
    const json = (value: object, headers = {}) => route.fulfill({ json: value, headers });
    if (url.pathname.endsWith('/enterprises') && request.method() === 'POST') {
      const body = request.postDataJSON(); enterprise = { ...body, id, factVersion: 'abc', facts: body.facts.map((fact: object) => ({ ...fact, verified: false })) };
      return json(enterprise, { ETag: '"abc"' });
    }
    if (url.pathname.endsWith(`/enterprises/${id}`)) return json(enterprise, { ETag: '"abc"' });
    if (url.pathname.endsWith('/policies')) { expect(url.searchParams.get('region')).toBe('440300'); return json({ items: [policy], nextCursor: null }); }
    if (url.pathname.endsWith('/assessment-runs') && request.method() === 'POST') { expect(request.postDataJSON().policyIds).toEqual([pid]); return json(run); }
    if (url.pathname.endsWith(`/assessment-runs/${rid}`)) return json(run);
    if (url.pathname.endsWith(`/policies/${pid}`)) { detailUrl = request.url(); return json({ ...policy, dateProvenance: { version: 1, effectiveFrom: { status: 'verified', source: 'body', locator: '第一条' }, effectiveTo: { status: 'unknown' }, applicationWindow: { status: 'not_applicable' } }, criteria: [{ id, title: '行业条件', expression: { op: 'and', children: [{ op: 'manual_review', reason: '人工核查' }, { op: 'not', child: { op: 'or', children: [{ op: 'industry_exclusion', factKey: 'industry', period: 'assessment', excluded: ['A'] }, { op: 'manual_review', reason: '另行核对' }] } }] }, sourceSpans: [ref] }] }); }
    return route.abort();
  });
  await page.goto('/#enterprise');
  await page.getByRole('button', { name: '保存当前样本' }).click();
  await expect(page.getByText('已保存合成企业：合成企业 A')).toBeVisible();
  await page.getByRole('button', { name: '机会列表' }).click();
  await expect(page.getByText('已审合成政策')).toBeVisible();
  await page.getByRole('checkbox', { name: '选择分析' }).check();
  for (const [theme, background, foreground] of [['light', 'rgb(23, 23, 23)', 'rgb(255, 255, 255)'], ['dark', 'rgb(237, 237, 237)', 'rgb(23, 23, 23)']] as const) {
    await page.evaluate(value => { document.documentElement.dataset.theme = value; }, theme);
    for (const name of ['刷新列表', '应用筛选', '清空选择', '查看详情']) {
      const button = page.getByRole('button', { name, exact: true });
      await expect(button).toHaveCSS('background-color', background);
      await expect(button).toHaveCSS('color', foreground);
    }
  }
  await page.getByRole('button', { name: '分析所选政策' }).click();
  await expect(page.getByText('不满足条件', { exact: true })).toBeVisible();
  for (const width of [375, 768, 1440]) {
    await page.setViewportSize({ width, height: 850 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    const layoutWidth = await page.getByRole('checkbox', { name: '选择分析' }).evaluate(element => (element as HTMLElement).offsetWidth);
    expect(layoutWidth).toBeLessThanOrEqual(24);
    await page.screenshot({ path: `test-results/real-opportunities-${width}.png`, fullPage: true });
  }
  await page.getByRole('button', { name: '查看详情' }).click();
  await expect(page.getByText('测试原文')).toBeVisible();
  await expect(page.getByText('2026-01-01 · 已核实 · 正文 · 第一条')).toBeVisible();
  await expect(page.getByText('未提供 · 不适用')).toBeVisible();
  await expect(page.getByRole('region', { name: '资格逻辑树' })).toBeVisible();
  await page.locator('.expression-tree details > summary').first().click();
  await expect(page.getByText('且（全部条件）')).toBeVisible();
  await expect(page.getByText('非', { exact: true })).toBeVisible();
  await expect(page.getByText('或（任一条件）')).toBeVisible();
  await expect(page.getByText('评估期间：排除行业代码 A')).toBeVisible();
  await expect(page.getByText('行业排除', { exact: true }).first()).toBeVisible();
  await expect(page.getByText('以下为该条款的规则结构；节点判断结果暂未提供。')).toBeVisible();
  await page.setViewportSize({ width: 375, height: 850 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: 'test-results/expression-tree-mobile.png', fullPage: true });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.getByRole('button', { name: '切换深色模式' }).click();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await page.locator('.expression-tree').screenshot({ path: 'test-results/expression-tree-dark.png' });
  await expect(page.getByText('事实已变化')).toBeVisible();
  expect(new URL(detailUrl).searchParams.get('version')).toBe('v1');
});

test('真实模式保留输入并显示接口错误，不切换成固定结果', async ({ page }) => {
  await page.route('**/api/v1/enterprises', route => route.fulfill({ status: 503, json: { error: { code: 'DEPENDENCY_UNAVAILABLE', message: '服务暂不可用', details: {} }, traceId: 'trace-test' } }));
  await page.goto('/#enterprise');
  await page.getByRole('button', { name: '保存当前样本' }).click();
  await expect(page.getByRole('alert')).toContainText('服务暂不可用');
  await expect(page.getByRole('alert')).toContainText('trace-test');
  await expect(page.getByLabel('示例企业名称')).toHaveValue('合成企业 A');
  await expect(page.getByText('静态合成演示 · 未进行真实资格判断')).toHaveCount(0);
});

test('新增布尔事实以 JSON 布尔值保存，比例和负增量可填写', async ({ page }) => {
  let posted: { facts: Array<{ key: string; value: unknown }> } | undefined;
  await page.route('**/api/v1/enterprises', async route => { posted = route.request().postDataJSON(); await route.fulfill({ status: 503, json: { error: { message: '测试终止' } } }); });
  await page.goto('/#enterprise');
  for (const [key, value] of [['creditRecord', 'true'], ['rdAddDeductionClaimed', 'false'], ['rdExpenseIncrease', '-125.50'], ['rdExpenseRevenueRatio', '0.03']]) {
    await page.getByRole('button', { name: '添加一项信息' }).click();
    const fact = page.locator('fieldset').last();
    await fact.getByLabel('信息类型').selectOption(key);
    await fact.getByRole('checkbox', { name: '未知' }).uncheck();
    if (key === 'creditRecord' || key === 'rdAddDeductionClaimed') await fact.getByLabel('值').selectOption(value);
    else await fact.getByLabel('值').fill(value);
  }
  await page.getByRole('button', { name: '保存当前样本' }).click();
  await expect(page.getByRole('alert')).toContainText('测试终止');
  expect(posted?.facts.find(f => f.key === 'creditRecord')?.value).toBe(true);
  expect(posted?.facts.find(f => f.key === 'rdAddDeductionClaimed')?.value).toBe(false);
  expect(posted?.facts.find(f => f.key === 'rdExpenseIncrease')?.value).toBe('-125.50');
  expect(posted?.facts.find(f => f.key === 'rdExpenseRevenueRatio')?.value).toBe('0.03');
});

test('真实模式移动端可读且错误摘要可定位', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto('/#enterprise');
  await page.getByLabel('示例企业名称').fill('');
  await page.getByRole('button', { name: '保存当前样本' }).click();
  await expect(page.getByRole('alert')).toBeFocused();
  await page.getByRole('link', { name: '请填写示例企业名称。' }).click();
  await expect(page.getByLabel('示例企业名称')).toBeFocused();
  for (const width of [375, 768, 1440]) {
    await page.setViewportSize({ width, height: 812 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({ path: `test-results/real-enterprise-${width}.png`, fullPage: true });
  }
});

for (const [state, label] of [['satisfied', '条件初步满足'], ['insufficient_evidence', '还缺资料'], ['conflict', '条款待人工核对']] as const) {
  test(`真实模式展示 ${state} 和独立失效状态`, async ({ page }) => {
    const evaluated = { ...assessment, result: state, criteriaResults: [{ ...assessment.criteriaResults[0], result: state, evidenceRefs: state === 'conflict' ? [ref, { ...ref, quote: '另一条冲突原文' }] : [ref], calculation: { formula: '(期初 + 期末) / 2', inputs: [{ factRef: { key: 'employeeCountStart', period }, value: '2' }], intermediateValues: ['2.5'], value: '2.5', unit: 'person' } }] };
    const snapshot = { ...run, assessments: [evaluated] };
    let enterprise: object = {};
    await page.route('**/api/v1/**', async route => {
    if (new URL(route.request().url()).pathname.endsWith('/auth/me')) return route.fallback();
      const req = route.request(); const url = new URL(req.url());
      if (url.pathname.endsWith('/enterprises') && req.method() === 'POST') { const body = req.postDataJSON(); enterprise = { ...body, id, factVersion: 'abc', facts: body.facts.map((f: object) => ({ ...f, verified: false })) }; return route.fulfill({ json: enterprise }); }
      if (url.pathname.endsWith(`/enterprises/${id}`)) return route.fulfill({ json: enterprise });
      if (url.pathname.endsWith('/policies')) return route.fulfill({ json: { items: [policy], nextCursor: null } });
      if (url.pathname.endsWith('/assessment-runs') || url.pathname.endsWith(`/assessment-runs/${rid}`)) return route.fulfill({ json: snapshot });
      if (url.pathname.endsWith(`/policies/${pid}`)) return route.fulfill({ json: { ...policy, status: 'closed', criteria: [{ id, title: '合成条件', sourceSpans: [ref] }] } });
      return route.abort();
    });
    await page.goto('/#enterprise'); await page.getByRole('button', { name: '保存当前样本' }).click();
    await page.getByRole('button', { name: '机会列表' }).click();
    await page.getByRole('checkbox', { name: '选择分析' }).check();
    await page.getByRole('button', { name: '分析所选政策' }).click();
    await expect(page.getByText(label).first()).toBeVisible();
    await page.getByRole('button', { name: '查看详情' }).click();
    await expect(page.getByText('规则结构无法识别，请核对政策来源。')).toBeVisible();
    await expect(page.getByText('依据已失效，待复核', { exact: true }).first()).toBeVisible();
    await expect(page.getByText('申报窗口已关闭').first()).toBeVisible();
    await expect(page.getByRole('region', { name: '服务端计算过程' })).toContainText('期初人数');
    await expect(page.getByRole('region', { name: '服务端计算过程' })).toContainText('2.5');
    await expect(page.getByRole('button', { name: /立即申报/ })).toHaveCount(0);
    if (state === 'conflict') await expect(page.getByText('另一条冲突原文')).toBeVisible();
    for (const width of [375, 768, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      if (state === 'conflict') await page.screenshot({ path: `test-results/real-conflict-${width}.png`, fullPage: true });
    }
  });
}

test('未保存画像切换页面后保留，提交期间禁止重复操作', async ({ page }) => {
  let requests = 0;
  await page.route('**/api/v1/policies**', route => route.fulfill({ json: { items: [], nextCursor: null } }));
  await page.route('**/api/v1/enterprises', async route => {
    requests++;
    await new Promise(resolve => setTimeout(resolve, 1000));
    await route.fulfill({ status: 422, json: { error: { code: 'VALIDATION_ERROR', message: '请检查字段' }, traceId: 'trace-422' } });
  });
  await page.goto('/#enterprise');
  await page.getByLabel('示例企业名称').fill('尚未保存的样本');
  await page.getByRole('button', { name: '机会列表' }).click();
  await page.getByRole('button', { name: '企业画像' }).click();
  await expect(page.getByLabel('示例企业名称')).toHaveValue('尚未保存的样本');
  await page.getByRole('button', { name: '保存当前样本' }).click();
  await expect(page.getByRole('button', { name: '机会列表' })).toBeDisabled();
  await expect(page.getByRole('button', { name: '保存中…' })).toBeDisabled();
  await expect(page.getByRole('alert')).toContainText('trace-422');
  await expect(page.getByLabel('示例企业名称')).toHaveValue('尚未保存的样本');
  expect(requests).toBe(1);
});

test('列表 403 和版本详情 404 明确显示，不回退到样例', async ({ page }) => {
  let denied = true;
  await page.route('**/api/v1/**', async route => {
    if (new URL(route.request().url()).pathname.endsWith('/auth/me')) return route.fallback();
    const url = new URL(route.request().url());
    if (url.pathname.endsWith('/policies')) return denied ? route.fulfill({ status: 403, json: { error: { code: 'FORBIDDEN', message: '无访问权限' }, traceId: 'trace-403' } }) : route.fulfill({ json: { items: [policy], nextCursor: null } });
    if (url.pathname.endsWith(`/policies/${pid}`)) return route.fulfill({ status: 404, json: { error: { code: 'POLICY_NOT_FOUND', message: '政策版本不存在' }, traceId: 'trace-404' } });
    return route.abort();
  });
  await page.goto('/#enterprise'); await page.getByRole('button', { name: '机会列表' }).click();
  await expect(page.getByRole('alert')).toContainText('trace-403');
  denied = false; await page.getByRole('button', { name: '刷新列表' }).click();
  await expect(page.getByText('已审合成政策')).toBeVisible();
  await page.getByRole('button', { name: '查看详情' }).click();
  await expect(page.getByRole('alert')).toContainText('trace-404');
  await expect(page.getByText('测试原文')).toHaveCount(0);
});

test('刷新运行失败不展示旧结论，错误政策版本不能充当快照', async ({ page }) => {
  let enterprise: object = {};
  let runReadFails = true;
  let wrongVersion = true;
  await page.route('**/api/v1/**', async route => {
    if (new URL(route.request().url()).pathname.endsWith('/auth/me')) return route.fallback();
    const req = route.request(); const url = new URL(req.url());
    if (url.pathname.endsWith('/enterprises') && req.method() === 'POST') { const body = req.postDataJSON(); enterprise = { ...body, id, factVersion: 'abc', facts: body.facts.map((f: object) => ({ ...f, verified: false })) }; return route.fulfill({ json: enterprise }); }
    if (url.pathname.endsWith(`/enterprises/${id}`)) return route.fulfill({ json: enterprise });
    if (url.pathname.endsWith('/policies')) return route.fulfill({ json: { items: [policy], nextCursor: null } });
    if (url.pathname.endsWith('/assessment-runs')) return route.fulfill({ json: run });
    if (url.pathname.endsWith(`/assessment-runs/${rid}`)) return runReadFails ? route.fulfill({ status: 503, json: { error: { message: '运行读取失败' } } }) : route.fulfill({ json: run });
    if (url.pathname.endsWith(`/policies/${pid}`)) return route.fulfill({ json: { ...policy, version: wrongVersion ? 'v2' : 'v1', criteria: [] } });
    return route.abort();
  });
  await page.goto('/#enterprise'); await page.getByRole('button', { name: '保存当前样本' }).click();
  await page.getByRole('button', { name: '机会列表' }).click();
  await page.getByRole('checkbox', { name: '选择分析' }).check();
  await page.getByRole('button', { name: '分析所选政策' }).click();
  await expect(page.getByText('不满足条件', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: '刷新列表' }).click();
  await expect(page.getByRole('alert')).toContainText('运行读取失败');
  await expect(page.getByText('结果暂不可用，请刷新后核对。')).toBeVisible();
  await expect(page.getByText('不满足条件', { exact: true })).toHaveCount(0);
  runReadFails = false; await page.getByRole('button', { name: '查看详情' }).click();
  await expect(page.getByRole('alert')).toContainText('政策版本与本次分析记录不一致');
  await expect(page.getByText('测试原文')).toHaveCount(0);
  wrongVersion = false;
  await page.getByRole('button', { name: '机会列表' }).click();
  await page.getByRole('button', { name: '查看详情' }).click();
  await expect(page.getByRole('alert')).toContainText('政策条件与本次分析记录不一致');
});

test('字段错误提示关联输入且摘要可定位至出错值', async ({ page }) => {
  await page.goto('/#enterprise');
  const income = page.locator('fieldset').nth(2);
  await income.getByRole('checkbox', { name: '未知' }).uncheck();
  await income.getByLabel('值').fill('1.234');
  await page.getByRole('button', { name: '保存当前样本' }).click();
  const input = income.getByLabel('值');
  await expect(input).toHaveAttribute('aria-invalid', 'true');
  await expect(input).toHaveAttribute('aria-describedby', 'fact-error-2');
  await page.getByRole('link', { name: /应纳税所得额请填写/ }).click();
  await expect(input).toBeFocused();
});

test('分页、筛选保留可见的选择计数且不显示固定样例入口', async ({ page }) => {
  const second = { ...policy, id: '44444444-4444-4444-8444-444444444444', title: '另一项合成政策', type: 'grant' };
  await page.route('**/api/v1/policies**', route => {
    const url = new URL(route.request().url());
    if (url.searchParams.get('cursor')) return route.fulfill({ json: { items: [second], nextCursor: null } });
    if (url.searchParams.get('type') === 'grant') return route.fulfill({ json: { items: [second], nextCursor: null } });
    return route.fulfill({ json: { items: [policy], nextCursor: 'next-page' } });
  });
  await page.goto('/#enterprise'); await page.getByRole('button', { name: '机会列表' }).click();
  await page.getByRole('checkbox', { name: '选择分析' }).check();
  await page.getByRole('button', { name: '加载更多' }).click();
  await expect(page.getByText('另一项合成政策')).toBeVisible();
  await page.getByLabel('政策类型').selectOption('grant');
  await page.getByRole('button', { name: '应用筛选' }).click();
  await expect(page.getByText('已选择 1 项政策', { exact: false })).toBeVisible();
  await expect(page.getByText('已审合成政策')).toHaveCount(0);
  await page.getByRole('button', { name: '账号与退出' }).click();
  await expect(page.locator('a[href*="mode=demo"]')).toHaveCount(0);
});

test('真实模式支持 hash 入口与浏览器前进后退', async ({ page }) => {
  await page.route('**/api/v1/policies**', route => route.fulfill({ json: { items: [policy], nextCursor: null } }));
  await page.goto('/#opportunities');
  await expect(page.getByText('已审合成政策')).toBeVisible();
  await page.getByRole('button', { name: '企业画像' }).click();
  await expect(page).toHaveURL(/#enterprise$/);
  await page.goBack();
  await expect(page.getByRole('heading', { name: '政策机会' })).toBeVisible();
  await page.goForward();
  await expect(page.getByRole('heading', { name: '先把企业情况说清楚' })).toBeVisible();
});

test('较早的列表响应不会覆盖更新的请求', async ({ page }) => {
  let count = 0;
  let releaseFirst!: () => void;
  let firstDone!: () => void;
  const waitFirst = new Promise<void>(resolve => { releaseFirst = resolve; });
  const finishedFirst = new Promise<void>(resolve => { firstDone = resolve; });
  await page.route('**/api/v1/policies**', async route => {
    count++;
    if (count === 1) {
      await waitFirst;
      await route.fulfill({ json: { items: [{ ...policy, title: '过期响应' }], nextCursor: null } });
      firstDone();
    } else await route.fulfill({ json: { items: [{ ...policy, title: '最新响应' }], nextCursor: null } });
  });
  await page.goto('/#opportunities');
  await expect(page.getByText('最新响应')).toBeVisible();
  releaseFirst(); await finishedFirst;
  await expect(page.getByText('过期响应')).toHaveCount(0);
  await expect(page.getByText('最新响应')).toBeVisible();
});

test('分析网络中断不自动重试，401 显示错误且不生成结论', async ({ page }) => {
  let attempts = 0;
  await page.route('**/api/v1/**', async route => {
    if (new URL(route.request().url()).pathname.endsWith('/auth/me')) return route.fallback();
    const req = route.request(); const url = new URL(req.url());
    if (url.pathname.endsWith('/enterprises')) { const body = req.postDataJSON(); return route.fulfill({ json: { ...body, id, factVersion: 'abc', facts: body.facts.map((f: object) => ({ ...f, verified: false })) } }); }
    if (url.pathname.endsWith('/policies')) return route.fulfill({ json: { items: [policy], nextCursor: null } });
    if (url.pathname.endsWith('/assessment-runs')) {
      attempts++;
      if (attempts === 1) return route.abort('failed');
      return route.fulfill({ status: 401, json: { error: { code: 'UNAUTHORIZED', message: '需要授权' }, traceId: 'trace-401' } });
    }
    return route.abort();
  });
  await page.goto('/#enterprise'); await page.getByRole('button', { name: '保存当前样本' }).click();
  await page.getByRole('button', { name: '机会列表' }).click();
  await page.getByRole('checkbox', { name: '选择分析' }).check();
  await page.getByRole('button', { name: '分析所选政策' }).click();
  await expect(page.getByRole('alert')).toContainText('无法连接服务');
  expect(attempts).toBe(1);
  await expect(page.getByText('尚未分析')).toBeVisible();
  await page.getByRole('button', { name: '分析所选政策' }).click();
  await expect(page.getByRole('alert')).toContainText('trace-401');
  expect(attempts).toBe(2);
  await expect(page.getByText('尚未分析')).toBeVisible();
});

test('人工核查条件保持证据不足并展示后端理由', async ({ page }) => {
  let enterprise: object = {};
  const result = { ...assessment, result: 'insufficient_evidence', validity: 'current', staleReasons: [], criteriaResults: [{ ...assessment.criteriaResults[0], result: 'insufficient_evidence', reason: '需人工核查法人资格', factRefs: [] }] };
  const snapshot = { ...run, assessments: [result] };
  await page.route('**/api/v1/**', async route => {
    if (new URL(route.request().url()).pathname.endsWith('/auth/me')) return route.fallback();
    const req = route.request(); const url = new URL(req.url());
    if (url.pathname.endsWith('/enterprises') && req.method() === 'POST') { const body = req.postDataJSON(); enterprise = { ...body, id, factVersion: 'abc', facts: body.facts.map((f: object) => ({ ...f, verified: false })) }; return route.fulfill({ json: enterprise }); }
    if (url.pathname.endsWith(`/enterprises/${id}`)) return route.fulfill({ json: enterprise });
    if (url.pathname.endsWith('/policies')) return route.fulfill({ json: { items: [policy], nextCursor: null } });
    if (url.pathname.endsWith('/assessment-runs') || url.pathname.endsWith(`/assessment-runs/${rid}`)) return route.fulfill({ json: snapshot });
    if (url.pathname.endsWith(`/policies/${pid}`)) return route.fulfill({ json: { ...policy, criteria: [{ id, title: '人工核查条件', expression: { op: 'manual_review', reason: '需人工核查法人资格' }, sourceSpans: [ref] }] } });
    return route.abort();
  });
  await page.goto('/#enterprise'); await page.getByRole('button', { name: '保存当前样本' }).click();
  await page.getByRole('button', { name: '机会列表' }).click();
  await page.getByRole('checkbox', { name: '选择分析' }).check();
  await page.getByRole('button', { name: '分析所选政策' }).click();
  await page.getByRole('button', { name: '查看详情' }).click();
  await expect(page.getByText('需人工核查法人资格', { exact: true })).toBeVisible();
  await expect(page.getByText('还缺资料').first()).toBeVisible();
  await expect(page.getByText('条件初步满足')).toHaveCount(0);
});

test('补问写入事实并重算，跳过不修改事实，报告按版本下载', async ({ page }) => {
  const question = { factRef: { key: 'taxableIncome', period }, prompt: '请填写应纳税所得额', reason: '影响一项政策', rank: 1 };
  const prep = { type: 'tax', handlingMode: 'tax_self_assessment', officialEntryUrl: 'https://www.gov.cn/', deadline: null, items: [
    ...(['facts_filled', 'facts_missing', 'manual_check', 'policy_closed'] as const).map((status, i) => ({ materialId: `M-${i}`, title: `材料${i}`, description: '核对材料', requiredFactRefs: [question.factRef], missing: i === 1 || i === 2, status })),
    { title: '留存凭证', description: '旧版材料', requiredFactRefs: [question.factRef], missing: false },
  ] };
  const first = { ...run, assessments: [{ ...assessment, result: 'insufficient_evidence', nextQuestion: question, preparation: prep }] };
  const secondId = '44444444-4444-4444-8444-444444444444';
  const second = { ...first, id: secondId, supersedesRunId: rid, assessments: [{ ...first.assessments[0], nextQuestion: { ...question, factRef: { key: 'creditRecord', period }, prompt: '诚信记录是否良好' } }] };
  const thirdId = '55555555-5555-4555-8555-555555555555';
  const third = { ...second, id: thirdId, supersedesRunId: secondId, assessments: [{ ...second.assessments[0], nextQuestion: null }] };
  let enterprise: any; let creates = 0; let patches = 0; let failReport = false; let reportSnapshot: object = third;
  await page.route('**/api/v1/**', async route => {
    if (new URL(route.request().url()).pathname.endsWith('/auth/me')) return route.fallback();
    const req = route.request(); const url = new URL(req.url());
    if (url.pathname.endsWith('/enterprises') && req.method() === 'POST') { const body = req.postDataJSON(); enterprise = { ...body, id, factVersion: 'abc', facts: body.facts.map((f: object) => ({ ...f, verified: false })) }; return route.fulfill({ json: enterprise, headers: { ETag: '"abc"', 'Access-Control-Expose-Headers': 'ETag' } }); }
    if (url.pathname.endsWith('/facts/taxableIncome')) { patches++; expect(req.headers()['if-match']).toBe('"abc"'); expect(req.postDataJSON()).toEqual({ value: '0', unit: 'CNY', period, source: 'user_input' }); enterprise = { ...enterprise, factVersion: 'def', facts: [...enterprise.facts, { key: 'taxableIncome', ...req.postDataJSON(), verified: false }] }; return route.fulfill({ json: enterprise, headers: { ETag: '"def"', 'Access-Control-Expose-Headers': 'ETag' } }); }
    if (url.pathname.endsWith('/policies')) return route.fulfill({ json: { items: [policy], nextCursor: null } });
    if (url.pathname.endsWith('/assessment-runs') && req.method() === 'POST') { creates++; const body = req.postDataJSON(); if (creates === 2) expect(body.supersedesRunId).toBe(rid); if (creates === 3) { expect(body.supersedesRunId).toBe(secondId); expect(body.skippedFactRefs).toEqual([{ key: 'creditRecord', period }]); } return route.fulfill({ json: creates === 1 ? first : creates === 2 ? second : third }); }
    if (url.pathname.endsWith(`/assessment-runs/${thirdId}/report.md`)) { expect(req.headers().accept).toBe('text/markdown'); if (failReport) return route.fulfill({ status: 503, json: { error: { message: '报告暂不可用' }, traceId: 'report-trace' } }); return route.fulfill({ body: '# 测试报告', contentType: 'text/markdown' }); }
    if (url.pathname.endsWith(`/assessment-runs/${thirdId}`)) return route.fulfill({ json: reportSnapshot });
    if (url.pathname.endsWith(`/assessment-runs/${rid}`)) return route.fulfill({ json: first });
    if (url.pathname.endsWith(`/policies/${pid}`)) return route.fulfill({ json: { ...policy, criteria: [{ id, title: '行业条件', sourceSpans: [ref] }] } });
    return route.abort();
  });
  await page.goto('/#enterprise'); await page.getByRole('button', { name: '保存当前样本' }).click();
  await page.getByRole('button', { name: '机会列表' }).click(); await page.getByRole('checkbox', { name: '选择分析' }).check(); await page.getByRole('button', { name: '分析所选政策' }).click();
  for (const width of [375, 768, 1440]) {
    await page.setViewportSize({ width, height: 850 });
    const input = await page.getByLabel('回答（元）').boundingBox();
    const button = await page.getByRole('button', { name: '保存并重新分析' }).boundingBox();
    expect(input && button && input.y + input.height <= button.y).toBeTruthy();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    if (width === 375 || width === 1440) await page.getByRole('region', { name: '优先补充问题' }).screenshot({ path: `test-results/question-${width}.png` });
  }
  await page.getByLabel('回答（元）').fill('1.234'); await page.getByRole('button', { name: '保存并重新分析' }).click();
  await expect(page.getByLabel('回答（元）')).toBeFocused(); await expect(page.getByLabel('回答（元）')).toHaveAttribute('aria-invalid', 'true');
  expect(patches).toBe(0);
  await page.getByLabel('回答（元）').fill('0'); await page.getByRole('button', { name: '保存并重新分析' }).click();
  await expect(page.getByRole('paragraph').filter({ hasText: '诚信记录是否良好' })).toBeVisible(); await page.getByRole('button', { name: '跳过（未知或不确定）' }).click();
  await expect(page.getByText(/当前没有需要补充的问题/)).toBeVisible(); expect(patches).toBe(1);
  await page.getByLabel('本次会话的分析历史').selectOption(rid);
  await expect(page.getByText('依据已失效，待复核', { exact: true })).toBeVisible();
  await expect(page.getByRole('heading', { name: '优先补充问题' })).toHaveCount(0);
  await page.getByLabel('本次会话的分析历史').selectOption(thirdId);
  await page.getByRole('button', { name: '清单与报告' }).click(); await expect(page.getByText('留存凭证')).toBeVisible();
  for (const label of ['所需事实已填写，不代表材料已提交或核验', '所需事实有缺项', '需人工核对', '政策已关闭', '材料状态未确认，请人工核对']) await expect(page.getByText(label, { exact: false })).toBeVisible();
  await expect(page.getByText('资料已提供', { exact: false })).toHaveCount(0);
  await expect(page.getByText('本次分析没有此类政策。')).toBeVisible();
  for (const width of [375, 768, 1440]) {
    await page.setViewportSize({ width, height: 850 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await expect(page.getByRole('heading', { name: '准备清单与报告' })).toBeVisible();
    await page.screenshot({ path: `test-results/real-report-${width}.png`, fullPage: true });
  }
  const downloadButton = page.getByRole('button', { name: '下载报告（Markdown 格式）' });
  await downloadButton.focus(); await expect(downloadButton).toBeFocused();
  const download = page.waitForEvent('download'); await page.keyboard.press('Enter'); expect((await download).suggestedFilename()).toBe(`assessment-${thirdId}.md`);
  failReport = true;
  await page.getByRole('button', { name: '下载报告（Markdown 格式）' }).click();
  await expect(page.getByRole('alert')).toContainText('报告暂不可用');
  await expect(page.getByRole('alert')).toContainText('report-trace');
  for (const invalid of [
    { ...prep.items[0], status: 'unknown' },
    { ...prep.items[0], materialId: undefined },
    { ...prep.items[0], status: undefined },
  ]) {
    reportSnapshot = { ...third, assessments: [{ ...third.assessments[0], preparation: { ...prep, items: [invalid] } }] };
    await page.getByRole('button', { name: '清单与报告' }).click();
    await expect(page.getByRole('alert')).toContainText('准备清单无效');
  }
});

test('补问冲突保留输入并读取当前画像；重算失败只重试分析', async ({ page }) => {
  const question = { factRef: { key: 'taxableIncome', period }, prompt: '补充所得额', reason: '需要数据', rank: 1 };
  const first = { ...run, assessments: [{ ...assessment, result: 'insufficient_evidence', nextQuestion: question }] };
  const next = { ...first, id: '66666666-6666-4666-8666-666666666666', assessments: [{ ...first.assessments[0], nextQuestion: null }] };
  let enterprise: any; let patches = 0; let creates = 0; let reads = 0;
  await page.route('**/api/v1/**', async route => {
    if (new URL(route.request().url()).pathname.endsWith('/auth/me')) return route.fallback();
    const req = route.request(); const path = new URL(req.url()).pathname;
    const headers = { ETag: '"version"', 'Access-Control-Expose-Headers': 'ETag' };
    if (path.endsWith('/enterprises') && req.method() === 'POST') { const body = req.postDataJSON(); enterprise = { ...body, id, factVersion: 'abc', facts: body.facts.map((f: object) => ({ ...f, verified: false })) }; return route.fulfill({ json: enterprise, headers }); }
    if (path.endsWith(`/enterprises/${id}`)) { reads++; return route.fulfill({ json: enterprise, headers }); }
    if (path.endsWith('/facts/taxableIncome')) { patches++; if (patches === 1) return route.fulfill({ status: 409, json: { error: { message: '画像已更改' }, traceId: 'conflict-id' } }); return route.fulfill({ json: enterprise, headers }); }
    if (path.endsWith('/policies')) return route.fulfill({ json: { items: [policy], nextCursor: null } });
    if (path.endsWith('/assessment-runs') && req.method() === 'POST') { creates++; if (creates === 2) return route.fulfill({ status: 503, json: { error: { message: '分析暂不可用' } } }); return route.fulfill({ json: creates === 1 ? first : next }); }
    return route.abort();
  });
  await page.goto('/#enterprise'); await page.getByRole('button', { name: '保存当前样本' }).click(); await page.getByRole('button', { name: '机会列表' }).click(); await page.getByRole('checkbox', { name: '选择分析' }).check(); await page.getByRole('button', { name: '分析所选政策' }).click();
  const answer = page.getByLabel('回答（元）'); await answer.fill('200'); await page.getByRole('button', { name: '保存并重新分析' }).click();
  await expect(page.getByRole('alert')).toContainText('画像已更改'); await expect(answer).toHaveValue('200'); expect(reads).toBe(1); expect(patches).toBe(1);
  await page.getByRole('button', { name: '保存并重新分析' }).click(); await expect(page.getByRole('alert')).toContainText('事实已保存，但分析未完成');
  await page.getByRole('button', { name: '重试分析' }).click(); await expect(page.getByText(/当前没有需要补充的问题/)).toBeVisible(); expect(patches).toBe(2); expect(creates).toBe(3);
});

test('补问写入网络中断后先读取画像且不自动重发', async ({ page }) => {
  const question = { factRef: { key: 'taxableIncome', period }, prompt: '补充所得额', reason: '需要数据', rank: 1 };
  const snapshot = { ...run, assessments: [{ ...assessment, result: 'insufficient_evidence', nextQuestion: question }] };
  let enterprise: any; let patches = 0; let reads = 0; let runReads = 0;
  await page.route('**/api/v1/**', async route => {
    if (new URL(route.request().url()).pathname.endsWith('/auth/me')) return route.fallback();
    const req = route.request(); const path = new URL(req.url()).pathname;
    const headers = { ETag: '"updated"', 'Access-Control-Expose-Headers': 'ETag' };
    if (path.endsWith('/enterprises') && req.method() === 'POST') { const body = req.postDataJSON(); enterprise = { ...body, id, factVersion: 'abc', facts: body.facts.map((f: object) => ({ ...f, verified: false })) }; return route.fulfill({ json: enterprise, headers }); }
    if (path.endsWith(`/enterprises/${id}`)) { reads++; return route.fulfill({ json: enterprise, headers }); }
    if (path.endsWith('/facts/taxableIncome')) { patches++; enterprise = { ...enterprise, facts: [...enterprise.facts.filter((fact: { key: string }) => fact.key !== 'taxableIncome'), { key: 'taxableIncome', value: '200', unit: 'CNY', period, source: 'user_input', verified: false }] }; return route.abort('failed'); }
    if (path.endsWith('/policies')) return route.fulfill({ json: { items: [policy], nextCursor: null } });
    if (path.endsWith('/assessment-runs')) return route.fulfill({ json: snapshot });
    if (path.endsWith(`/assessment-runs/${rid}`)) return ++runReads === 1 ? route.fulfill({ status: 503, json: { error: { message: '运行暂不可用' } } }) : route.fulfill({ json: snapshot });
    return route.abort();
  });
  await page.goto('/#enterprise'); await page.getByRole('button', { name: '保存当前样本' }).click(); await page.getByRole('button', { name: '机会列表' }).click(); await page.getByRole('checkbox', { name: '选择分析' }).check(); await page.getByRole('button', { name: '分析所选政策' }).click();
  await page.getByLabel('回答（元）').fill('200'); await page.getByRole('button', { name: '保存并重新分析' }).click();
  await expect(page.getByRole('alert')).toContainText('请重新读取画像并核对后重试');
  await expect(page.getByText('当前填写的内容：200')).toBeVisible();
  await expect(page.getByLabel('回答（元）')).toHaveValue('200');
  await expect(page.getByRole('region', { name: '本次分析结果分布' })).toHaveCount(0);
  await expect(page.getByText('结果暂不可用，请刷新后核对。')).toBeVisible();
  expect(reads).toBe(1); expect(patches).toBe(1);
  await page.getByRole('button', { name: '刷新列表' }).click();
  await expect(page.getByRole('alert')).toContainText('运行暂不可用');
  await expect(page.getByRole('region', { name: '本次分析结果分布' })).toHaveCount(0);
  await expect(page.getByLabel('回答（元）')).toHaveValue('200');
  expect(patches).toBe(1);
  await page.getByRole('button', { name: '刷新列表' }).click();
  await expect(page.getByRole('region', { name: '本次分析结果分布' })).toBeVisible();
  await expect(page.getByLabel('回答（元）')).toHaveValue('200');
  expect(runReads).toBe(2); expect(patches).toBe(1);
});

test('历史切换保留各运行跳过记录，报告加载失败提示不可用', async ({ page }) => {
  const otherId = '77777777-7777-4777-8777-777777777777';
  const ref1 = { key: 'taxableIncome', period }; const ref2 = { key: 'creditRecord', period };
  const q = (factRef: object, prompt: string) => ({ factRef, prompt, reason: '缺少事实', rank: 1 });
  const first = { ...run, assessments: [{ ...assessment, nextQuestion: q(ref1, '第一问') }] };
  const second = { ...first, id: otherId, assessments: [{ ...first.assessments[0], nextQuestion: q(ref2, '第二问') }] };
  let posts = 0; let failRun = false; let lastSkipped: unknown;
  await page.route('**/api/v1/**', route => {
    if (new URL(route.request().url()).pathname.endsWith('/auth/me')) return route.fallback();
    const req = route.request(); const path = new URL(req.url()).pathname;
    if (path.endsWith('/enterprises') && req.method() === 'POST') { const body = req.postDataJSON(); return route.fulfill({ json: { ...body, id, factVersion: 'abc', facts: body.facts.map((f: object) => ({ ...f, verified: false })) } }); }
    if (path.endsWith('/policies')) return route.fulfill({ json: { items: [policy], nextCursor: null } });
    if (path.endsWith('/assessment-runs') && req.method() === 'POST') { posts++; if (posts === 3) { lastSkipped = req.postDataJSON().skippedFactRefs; return route.fulfill({ status: 503, json: { error: { message: '测试终止' } } }); } return route.fulfill({ json: posts === 1 ? first : second }); }
    if (path.endsWith(`/assessment-runs/${rid}`)) return route.fulfill({ json: first });
    if (path.endsWith(`/assessment-runs/${otherId}`)) return failRun ? route.fulfill({ status: 503, json: { error: { message: '加载失败' } } }) : route.fulfill({ json: second });
    return route.abort();
  });
  await page.goto('/#enterprise'); await page.getByRole('button', { name: '保存当前样本' }).click(); await page.getByRole('button', { name: '机会列表' }).click(); await page.getByRole('checkbox', { name: '选择分析' }).check(); await page.getByRole('button', { name: '分析所选政策' }).click();
  await page.getByRole('button', { name: '跳过（未知或不确定）' }).click(); await expect(page.getByText('第二问')).toBeVisible();
  await page.getByLabel('本次会话的分析历史').selectOption(rid); await page.getByLabel('本次会话的分析历史').selectOption(otherId);
  await page.getByRole('button', { name: '跳过（未知或不确定）' }).click(); await expect(page.getByRole('alert')).toContainText('测试终止'); expect(lastSkipped).toEqual([ref1, ref2]);
  await expect(page.getByRole('region', { name: '本次分析结果分布' })).toHaveCount(0);
  await expect(page.getByText('重新分析尚未确认，请重试分析。')).toBeVisible();
  failRun = true; await page.getByRole('button', { name: '清单与报告' }).click();
  await expect(page.getByRole('alert')).toContainText('加载失败'); await expect(page.getByText('报告暂不可用。', { exact: true })).toBeVisible();
  await expect(page.getByText('请先完成分析，再打开报告。')).toHaveCount(0);
});

test('结果分布按完整 run 四态计数，筛选不改变范围且刷新失败不显示旧分布', async ({ page }) => {
  // M3 合成对账样例：四态 2/2/1/1，失效与四态重叠，非真实政策结果。
  const states = ['satisfied', 'satisfied', 'not_satisfied', 'insufficient_evidence', 'conflict', 'not_satisfied'];
  const policyIds = states.map((_, index) => `22222222-2222-4222-8222-22222222222${index + 1}`);
  const snapshot = { ...run, policyVersionMap: Object.fromEntries(policyIds.map(policyId => [policyId, 'v1'])), assessments: states.map((result, index) => ({ ...assessment, policyId: policyIds[index], result, validity: index === 1 ? 'stale' : 'current' })) };
  let refreshMode: 'ok' | 'wrong-id' | 'error' = 'ok';
  await page.route('**/api/v1/**', async route => {
    if (new URL(route.request().url()).pathname.endsWith('/auth/me')) return route.fallback();
    const request = route.request(); const path = new URL(request.url()).pathname;
    if (path.endsWith('/enterprises')) { const body = request.postDataJSON(); return route.fulfill({ json: { ...body, id, factVersion: 'abc', facts: body.facts.map((fact: object) => ({ ...fact, verified: false })) } }); }
    if (path.endsWith('/policies')) return route.fulfill({ json: { items: [...policyIds.map((policyId, index) => ({ ...policy, id: policyId, title: `分析政策 ${index + 1}` })), { ...policy, id: '22222222-2222-4222-8222-222222222227', title: '未分析候选' }], nextCursor: null } });
    if (path.endsWith('/assessment-runs')) { expect(request.postDataJSON().policyIds).toEqual(policyIds); return route.fulfill({ json: snapshot }); }
    if (path.endsWith(`/assessment-runs/${rid}`)) return refreshMode === 'error' ? route.fulfill({ status: 503, json: { error: { message: '刷新失败' } } }) : route.fulfill({ json: refreshMode === 'wrong-id' ? { ...snapshot, id: '99999999-9999-4999-8999-999999999999' } : snapshot });
    return route.abort();
  });
  await page.goto('/#enterprise');
  await page.getByRole('button', { name: '保存当前样本' }).click();
  await page.getByRole('button', { name: '机会列表' }).click();
  await expect(page.getByText('未分析候选')).toBeVisible();
  for (const checkbox of (await page.getByRole('checkbox', { name: '选择分析' }).all()).slice(0, 6)) await checkbox.check();
  await page.getByRole('button', { name: '分析所选政策' }).click();
  const chart = page.getByRole('region', { name: '本次分析结果分布' });
  await expect(chart).toContainText('本次分析的 6 项政策');
  for (const [label, count] of [['条件初步满足', 2], ['不满足条件', 2], ['还缺资料', 1], ['条款待人工核对', 1]] as const) await expect(chart).toContainText(`${label}：${count} 项`);
  await expect(chart).toContainText('其中 1 项依据已失效');
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.getByRole('button', { name: '切换深色模式' }).click();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await expect(chart).toBeVisible();
  await chart.screenshot({ path: 'test-results/result-distribution-dark.png' });
  await page.getByLabel('政策类型').selectOption('grant');
  await page.getByRole('button', { name: '应用筛选' }).click();
  await expect(chart).toContainText('本次分析的 6 项政策');
  refreshMode = 'wrong-id';
  await page.getByRole('button', { name: '刷新列表' }).click();
  await expect(page.getByRole('alert')).toContainText('返回的分析记录与请求不一致');
  await expect(chart).toHaveCount(0);
  refreshMode = 'error';
  await page.getByRole('button', { name: '刷新列表' }).click();
  await expect(chart).toHaveCount(0);
  await expect(page.getByText('分析结果分布暂不可用，请刷新后核对。')).toBeVisible();
});

test('空分析结果与未知结果状态不会误显示分布', async ({ page }) => {
  let scenario: 'empty' | 'unknown' | 'duplicate' = 'empty';
  await page.route('**/api/v1/**', async route => {
    if (new URL(route.request().url()).pathname.endsWith('/auth/me')) return route.fallback();
    const request = route.request(); const path = new URL(request.url()).pathname;
    if (path.endsWith('/enterprises')) { const body = request.postDataJSON(); return route.fulfill({ json: { ...body, id, factVersion: 'abc', facts: body.facts.map((fact: object) => ({ ...fact, verified: false })) } }); }
    if (path.endsWith('/policies')) return route.fulfill({ json: { items: [policy], nextCursor: null } });
    if (path.endsWith('/assessment-runs')) return route.fulfill({ json: { ...run, assessments: scenario === 'unknown' ? [{ ...assessment, result: 'unknown' }] : scenario === 'duplicate' ? [assessment, assessment] : [] } });
    return route.abort();
  });
  await page.goto('/#enterprise'); await page.getByRole('button', { name: '保存当前样本' }).click();
  await page.getByRole('button', { name: '机会列表' }).click(); await page.getByRole('checkbox', { name: '选择分析' }).check();
  await page.getByRole('button', { name: '分析所选政策' }).click();
  await expect(page.getByRole('region', { name: '本次分析结果分布' })).toContainText('本次分析没有结果。');
  scenario = 'unknown';
  await page.getByRole('button', { name: '分析所选政策' }).click();
  await expect(page.getByRole('alert')).toContainText('未知判断状态');
  await expect(page.getByRole('region', { name: '本次分析结果分布' })).toHaveCount(0);
  scenario = 'duplicate';
  await page.getByRole('button', { name: '分析所选政策' }).click();
  await expect(page.getByRole('alert')).toContainText('政策标识缺失或重复');
  await expect(page.getByRole('region', { name: '本次分析结果分布' })).toHaveCount(0);
});

test('政策规则结构展示各类型与数值，未知节点不伪造结构', async ({ page }) => {
  // SME-003/004 阈值取自 data/policies/criteria_review.csv；其余为合成规则。
  const expressions = [
    { op: 'quarterly_average', metric: 'employeeCount', period: 'assessment', comparator: 'lte', value: '300', unit: 'person' },
    { op: 'quarterly_average', metric: 'assets', period: 'assessment', comparator: 'lte', value: '50000000.00', unit: 'CNY' },
    { op: 'compare', factKey: 'independentLegalEntity', period, comparator: 'eq', value: false, unit: 'boolean' },
    { op: 'date', factKey: 'establishedDate', period: 'assessment', comparator: 'gte', value: '2020-01-01' },
    { op: 'industry_exclusion', factKey: 'industry', period: 'assessment', excluded: ['C16', 'H61'] },
    { op: 'manual_review', reason: '需人工确认' },
    { op: 'future_operator', value: 'unknown' },
    { op: 'quarterly_average', metric: 'assets', period: 'assessment', comparator: 'lte', value: '300', unit: 'person' },
  ];
  await page.route('**/api/v1/**', route => {
    if (new URL(route.request().url()).pathname.endsWith('/auth/me')) return route.fallback();
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/policies')) return route.fulfill({ json: { items: [policy], nextCursor: null } });
    if (path.endsWith(`/policies/${pid}`)) return route.fulfill({ json: { ...policy, criteria: expressions.map((expression, index) => ({ id: `criterion-${index}`, title: `条件 ${index + 1}`, expression, sourceSpans: [ref] })) } });
    return route.abort();
  });
  await page.goto('/#opportunities');
  await page.getByRole('button', { name: '查看详情' }).click();
  const trees = page.locator('.expression-tree');
  await expect(trees).toHaveCount(8);
  await expect(trees.nth(0)).toContainText('评估期间：从业人数 小于或等于 300 人');
  await expect(trees.nth(1)).toContainText('评估期间：资产 小于或等于 50000000.00 元');
  await expect(trees.nth(2)).toContainText('2026-01-01 至 2026-12-31：是否具有独立法人资格 等于 否');
  await expect(trees.nth(3)).toContainText('成立日期 大于或等于 2020-01-01');
  await expect(trees.nth(4)).toContainText('排除行业代码 C16、H61');
  await expect(trees.nth(5)).toContainText('人工核查：需人工确认');
  await expect(trees.nth(6)).toContainText('规则结构无法识别');
  await expect(trees.nth(6).locator('li')).toHaveCount(0);
  await expect(trees.nth(7)).toContainText('规则结构无法识别');
  await expect(trees.nth(7).locator('li')).toHaveCount(0);
});

for (const theme of ['light', 'dark']) test(`窄屏下深层资格规则可阅读且不造成横向溢出：${theme}`, async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 800 });
  await page.addInitScript(value => localStorage.setItem('huice-theme', value), theme);
  let expression: object = { op: 'manual_review', reason: '请核对企业提交的证明材料' };
  for (let i = 0; i < 20; i++) expression = { op: 'not', child: expression };
  await page.route('**/api/v1/**', route => {
    if (new URL(route.request().url()).pathname.endsWith('/auth/me')) return route.fallback();
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/policies')) return route.fulfill({ json: { items: [policy], nextCursor: null } });
    if (path.endsWith(`/policies/${pid}`)) return route.fulfill({ json: { ...policy, criteria: [{ id: 'deep', title: '嵌套条件', expression, sourceSpans: [ref] }] } });
    return route.abort();
  });
  await page.goto('/#opportunities');
  await page.getByRole('button', { name: '查看详情' }).click();
  await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
  const summary = page.getByText('查看资格逻辑结构');
  for (let i = 0; i < 80 && !(await summary.evaluate(el => el === document.activeElement)); i++) await page.keyboard.press('Tab');
  await expect(summary).toBeFocused();
  expect(await summary.evaluate(el => getComputedStyle(el).outlineStyle)).not.toBe('none');
  await expect(page.locator('.expression-tree')).toHaveAttribute('open', '');
  for (const branch of await page.locator('.expression-tree details').all()) await branch.locator(':scope > summary').click();
  await expect(page.getByText('请核对企业提交的证明材料')).toBeVisible();
  const leaf = page.locator('.expression-tree li').last();
  expect((await leaf.boundingBox())?.width).toBeGreaterThanOrEqual(80);
  await page.locator('.expression-tree').screenshot({ path: `test-results/deep-tree-${theme}.png` });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
});

for (const theme of ['light', 'dark']) test(`窄屏下嵌套分支保留规则父子关系：${theme}`, async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 800 });
  await page.addInitScript(value => localStorage.setItem('huice-theme', value), theme);
  const leaf = (reason: string) => ({ op: 'manual_review', reason });
  const expression = { op: 'and', children: [leaf('外层条件一'), { op: 'or', children: [leaf('第二层条件一'), { op: 'and', children: [leaf('第三层条件一'), { op: 'or', children: [leaf('第四层条件一'), leaf('第四层条件二')] }] }, leaf('第二层条件三')] }, leaf('外层条件三')] };
  await page.route('**/api/v1/**', route => {
    if (new URL(route.request().url()).pathname.endsWith('/auth/me')) return route.fallback();
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/policies')) return route.fulfill({ json: { items: [policy], nextCursor: null } });
    if (path.endsWith(`/policies/${pid}`)) return route.fulfill({ json: { ...policy, criteria: [{ id: 'branch', title: '嵌套分支', expression, sourceSpans: [ref] }] } });
    return route.abort();
  });
  await page.goto('/#opportunities');
  await page.getByRole('button', { name: '查看详情' }).click();
  const tree = page.locator('.expression-tree');
  for (const branch of await tree.locator('details').all()) await branch.locator(':scope > summary').click();
  await expect(tree.locator('li')).toHaveCount(11);
  expect((await tree.locator('.expression-path').allTextContents()).map(text => text.trim())).toEqual(['1', '1.1', '1.2', '1.2.1', '1.2.2', '1.2.2.1', '1.2.2.2', '1.2.2.2.1', '1.2.2.2.2', '1.2.3', '1.3']);
  await expect(tree.getByText('第四层条件二', { exact: false })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
  await tree.screenshot({ path: `test-results/branched-tree-${theme}.png` });
});

test('历史分析的政策版本缺失时明确提示且不替换当前版本', async ({ page }) => {
  let enterprise: object = {};
  let requestedVersion: string | null = null;
  await page.route('**/api/v1/**', async route => {
    if (new URL(route.request().url()).pathname.endsWith('/auth/me')) return route.fallback();
    const request = route.request(); const url = new URL(request.url());
    if (url.pathname.endsWith('/enterprises') && request.method() === 'POST') { const body = request.postDataJSON(); enterprise = { ...body, id, factVersion: 'abc', facts: body.facts.map((fact: object) => ({ ...fact, verified: false })) }; return route.fulfill({ json: enterprise }); }
    if (url.pathname.endsWith(`/enterprises/${id}`)) return route.fulfill({ json: enterprise });
    if (url.pathname.endsWith('/policies')) return route.fulfill({ json: { items: [policy], nextCursor: null } });
    if (url.pathname.endsWith('/assessment-runs') || url.pathname.endsWith(`/assessment-runs/${rid}`)) return route.fulfill({ json: run });
    if (url.pathname.endsWith(`/policies/${pid}`)) { requestedVersion = url.searchParams.get('version'); return route.fulfill({ status: 404, json: { error: { code: 'POLICY_NOT_FOUND', message: '未找到政策', details: {} }, traceId: 'historical-404' } }); }
    return route.abort();
  });
  await page.goto('/#enterprise'); await page.getByRole('button', { name: '保存当前样本' }).click();
  await page.getByRole('button', { name: '机会列表' }).click(); await page.getByRole('checkbox', { name: '选择分析' }).check();
  await page.getByRole('button', { name: '分析所选政策' }).click(); await page.getByRole('button', { name: '查看详情' }).click();
  await expect(page.getByRole('alert')).toContainText('本次分析对应的政策版本无法读取，不能以当前版本替代。');
  await expect(page.getByRole('alert')).toContainText('historical-404');
  expect(requestedVersion).toBe('v1');
  await expect(page.getByText('查看资格逻辑结构')).toHaveCount(0);
});

test('重新分析进行中不把旧分布显示为本次结果', async ({ page }) => {
  let runs = 0;
  let release!: () => void;
  const pending = new Promise<void>(resolve => { release = resolve; });
  await page.route('**/api/v1/**', async route => {
    if (new URL(route.request().url()).pathname.endsWith('/auth/me')) return route.fallback();
    const request = route.request(); const path = new URL(request.url()).pathname;
    if (path.endsWith('/enterprises')) { const body = request.postDataJSON(); return route.fulfill({ json: { ...body, id, factVersion: 'abc', facts: body.facts.map((fact: object) => ({ ...fact, verified: false })) } }); }
    if (path.endsWith('/policies')) return route.fulfill({ json: { items: [policy], nextCursor: null } });
    if (path.endsWith('/assessment-runs')) {
      if (++runs === 1) return route.fulfill({ json: run });
      if (runs > 2) return route.fulfill({ json: { ...run, id: '44444444-4444-4444-8444-444444444444' } });
      await pending;
      return route.fulfill({ status: 503, json: { error: { message: '重新分析失败' } } });
    }
    if (path.endsWith(`/assessment-runs/${rid}`)) return route.fulfill({ json: run });
    return route.abort();
  });
  await page.goto('/#enterprise'); await page.getByRole('button', { name: '保存当前样本' }).click();
  await page.getByRole('button', { name: '机会列表' }).click(); await page.getByRole('checkbox', { name: '选择分析' }).check();
  await page.getByRole('button', { name: '分析所选政策' }).click();
  await expect(page.getByRole('region', { name: '本次分析结果分布' })).toBeVisible();
  await page.getByRole('button', { name: '分析所选政策' }).click();
  await expect(page.getByText('正在更新分析结果…')).toBeVisible();
  await expect(page.getByRole('region', { name: '本次分析结果分布' })).toHaveCount(0);
  release();
  await expect(page.getByRole('alert')).toContainText('重新分析失败');
  await expect(page.getByText('分析结果分布暂不可用，请刷新后核对。')).toBeVisible();
  await expect(page.getByRole('region', { name: '本次分析结果分布' })).toHaveCount(0);
  await page.getByRole('button', { name: '刷新列表' }).click();
  await expect(page.getByRole('region', { name: '本次分析结果分布' })).toBeVisible();
  await expect(page.getByText('最近一次新分析结果未确认；当前记录来自此前的分析。')).toBeVisible();
  await page.getByRole('button', { name: '分析所选政策' }).click();
  await expect(page.getByText('最近一次新分析结果未确认；当前记录来自此前的分析。')).toHaveCount(0);
});

test('审核员运行结果位于企业列表之后，列表按钮保持间距', async ({ page }) => {
  await page.route('**/api/v1/**', async route => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith('/auth/me')) return route.fallback();
    if (url.pathname.endsWith('/enterprises')) return route.fulfill({ json: { items: [{ id, nameSynthetic: '测试企业', period, ownership: 'other' }, { id: '44444444-4444-4444-8444-444444444444', nameSynthetic: '另一家企业', period, ownership: 'other' }, { id: '55555555-5555-4555-8555-555555555555', nameSynthetic: '第三家企业', period, ownership: 'other' }], nextCursor: null } });
    if (url.pathname.endsWith(`/enterprises/${id}`)) return route.fulfill({ json: { id, nameSynthetic: '测试企业', facts: [] } });
    if (url.pathname.endsWith('/assessment-runs')) return route.fulfill({ json: { items: [{ id: rid, enterpriseId: id, status: 'succeeded', reportAvailable: true, createdAt: '2026-11-15T03:44:39.942642Z', asOf: '2026-11-15T03:44:39Z' }], nextCursor: null } });
    if (url.pathname.endsWith(`/assessment-runs/${rid}`)) return route.fulfill({ json: run });
    if (url.pathname.endsWith(`/policies/${pid}`)) return route.fulfill({ json: { ...policy, criteria: [] } });
    return route.abort();
  });
  await page.goto('/#enterprise');
  await page.getByRole('button', { name: '企业与运行记录' }).click();
  await page.getByRole('button', { name: '读取企业列表' }).click();
  await page.getByRole('button', { name: '测试企业' }).click();
  await expect(page.getByText('2026-11-15 11:44:39（北京时间） · 已完成')).toBeVisible();
  await expect(page.locator('.reviewer-read')).not.toContainText(rid);
  await expect(page.locator('.reviewer-read')).not.toContainText(id);
  for (const width of [375, 1440]) {
    await page.setViewportSize({ width, height: 850 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    const buttons = page.locator('.reviewer-enterprises button');
    const first = await buttons.nth(0).boundingBox();
    const second = await buttons.nth(1).boundingBox();
    const third = await buttons.nth(2).boundingBox();
    expect(first && second && second.y - first.y - first.height).toBeGreaterThanOrEqual(10);
    expect(second && third && third.y - second.y - second.height).toBeGreaterThanOrEqual(10);
    const row = page.locator('.reviewer-runs li');
    const view = await row.getByRole('button', { name: '查看结果' }).boundingBox();
    const download = await row.getByRole('button', { name: '下载报告' }).boundingBox();
    expect(view && download && (view.x + view.width < download.x || view.y + view.height < download.y)).toBeTruthy();
  }
  await page.getByRole('button', { name: '查看结果' }).click();
  await expect(page.getByRole('heading', { name: '已审合成政策' })).toBeVisible();
  await expect(page.locator('.reviewer-result')).toBeFocused();
  expect(await page.locator('.reviewer-result').evaluate(element => !!(element.compareDocumentPosition(document.querySelector('.reviewer-enterprises')!) & Node.DOCUMENT_POSITION_PRECEDING))).toBe(true);
  expect(await page.locator('.reviewer-result').evaluate(element => !!(element.compareDocumentPosition(document.querySelector('.reviewer-runs')!) & Node.DOCUMENT_POSITION_FOLLOWING))).toBe(true);
});

test('首次分析结果未确认时读取已提交记录而不重复分析', async ({ page }) => {
  let posts = 0;
  await page.route('**/api/v1/**', route => {
    const req = route.request(), url = new URL(req.url());
    if (url.pathname.endsWith('/auth/me')) return route.fallback();
    if (url.pathname.endsWith('/enterprises') && req.method() === 'POST') return route.fulfill({ json: { ...req.postDataJSON(), id, factVersion: 'abc' }, headers: { ETag: `"${'a'.repeat(64)}"` } });
    if (url.pathname.endsWith('/policies')) return route.fulfill({ json: { items: [policy], nextCursor: null } });
    if (url.pathname.endsWith('/assessment-runs') && req.method() === 'POST') { posts++; return route.fulfill({ status: 503, json: { error: { code: 'RUN_RESULT_UNCONFIRMED', message: '结果未确认', details: { runId: rid } }, traceId: 't' } }); }
    if (url.pathname.endsWith(`/assessment-runs/${rid}`)) return route.fulfill({ json: run });
    return route.abort();
  });
  await page.goto('/#enterprise'); await page.getByRole('button', { name: '保存当前样本' }).click();
  await page.getByRole('button', { name: '机会列表' }).click(); await page.getByRole('checkbox', { name: '选择分析' }).check(); await page.getByRole('button', { name: '分析所选政策' }).click();
  await expect(page.getByRole('button', { name: '分析所选政策' })).toBeDisabled();
  await expect(page.locator('main')).not.toContainText(rid);
  await page.getByRole('button', { name: '读取已提交的结果' }).click();
  await expect(page.getByText('不满足条件', { exact: true })).toBeVisible();
  expect(posts).toBe(1);
});

test('补充事实后的分析结果未确认时恢复已提交记录', async ({ page }) => {
  const question = { factRef: { key: 'taxableIncome', period }, prompt: '请填写应纳税所得额', reason: '影响一项政策', rank: 1 };
  const first = { ...run, assessments: [{ ...assessment, result: 'insufficient_evidence', nextQuestion: question }] };
  const nextId = '44444444-4444-4444-8444-444444444444';
  const second = { ...run, id: nextId };
  let posts = 0; let enterprise: any;
  await page.route('**/api/v1/**', route => {
    const req = route.request(), url = new URL(req.url());
    if (url.pathname.endsWith('/auth/me')) return route.fallback();
    if (url.pathname.endsWith('/enterprises') && req.method() === 'POST') { enterprise = { ...req.postDataJSON(), id, factVersion: 'abc' }; return route.fulfill({ json: enterprise, headers: { ETag: `"${'a'.repeat(64)}"`, 'Access-Control-Expose-Headers': 'ETag' } }); }
    if (url.pathname.endsWith('/facts/taxableIncome')) return route.fulfill({ json: enterprise, headers: { ETag: `"${'b'.repeat(64)}"`, 'Access-Control-Expose-Headers': 'ETag' } });
    if (url.pathname.endsWith('/policies')) return route.fulfill({ json: { items: [policy], nextCursor: null } });
    if (url.pathname.endsWith('/assessment-runs') && req.method() === 'POST') { posts++; return posts === 1 ? route.fulfill({ json: first }) : route.fulfill({ status: 503, json: { error: { code: 'RUN_RESULT_UNCONFIRMED', message: '结果未确认', details: { runId: nextId } }, traceId: 't' } }); }
    if (url.pathname.endsWith(`/assessment-runs/${nextId}`)) return route.fulfill({ json: second });
    return route.abort();
  });
  await page.goto('/#enterprise'); await page.getByRole('button', { name: '保存当前样本' }).click();
  await page.getByRole('button', { name: '机会列表' }).click(); await page.getByRole('checkbox', { name: '选择分析' }).check(); await page.getByRole('button', { name: '分析所选政策' }).click();
  await page.getByLabel('回答（元）').fill('100'); await page.getByRole('button', { name: '保存并重新分析' }).click();
  await expect(page.getByRole('button', { name: '重试分析' })).toHaveCount(0);
  await page.getByRole('button', { name: '读取已提交的结果' }).click();
  await expect(page.getByText('不满足条件', { exact: true })).toBeVisible();
  expect(posts).toBe(2);
});

test('刷新页面后仍可恢复已提交的分析', async ({ page }) => {
  let posts = 0;
  await page.route('**/api/v1/**', route => {
    const req = route.request(), url = new URL(req.url());
    if (url.pathname.endsWith('/auth/me')) return route.fulfill({ json: { user: { id: 'u', username: 'u', role: 'enterprise', enterpriseId: id }, csrfToken: '0123456789abcdef', expiresAt: '2030-01-01T00:00:00Z' } });
    if (url.pathname.endsWith(`/enterprises/${id}`)) return route.fulfill({ json: { id, nameSynthetic: '测试企业', period, factVersion: 'v1', facts: [{ key: 'region', value: '440300', unit: 'code', period, source: 'user_input', verified: false }, { key: 'industry', value: 'C39', unit: 'code', period, source: 'user_input', verified: false }] }, headers: { ETag: `"${'a'.repeat(64)}"`, 'Access-Control-Expose-Headers': 'ETag' } });
    if (url.pathname.endsWith('/policies')) return route.fulfill({ json: { items: [policy], nextCursor: null } });
    if (url.pathname.endsWith('/assessment-runs') && req.method() === 'POST') { posts++; return route.fulfill({ status: 503, json: { error: { code: 'RUN_RESULT_UNCONFIRMED', message: '结果未确认', details: { runId: rid } }, traceId: 't' } }); }
    if (url.pathname.endsWith(`/assessment-runs/${rid}`)) return route.fulfill({ json: run });
    return route.abort();
  });
  await page.goto('/#enterprise'); await expect(page.getByText('已保存合成企业：测试企业')).toBeVisible();
  await page.getByRole('button', { name: '机会列表' }).click(); await page.getByRole('checkbox', { name: '选择分析' }).check(); await page.getByRole('button', { name: '分析所选政策' }).click();
  await expect(page.getByRole('button', { name: '读取已提交的结果' })).toBeVisible();
  await page.reload();
  await expect(page.getByRole('button', { name: '读取已提交的结果' })).toBeVisible();
  await page.getByRole('button', { name: '读取已提交的结果' }).click();
  await expect(page.getByText('不满足条件', { exact: true })).toBeVisible();
  expect(posts).toBe(1);
});

test('企业列表逐项出现，同一列表重读不重复播放', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'no-preference' });
  await page.addInitScript(() => {
    (window as any).enterpriseAnimations = [];
    document.addEventListener('animationstart', event => {
      if (event.animationName === 'reviewer-enterprise-enter') (window as any).enterpriseAnimations.push({ text: (event.target as HTMLElement).textContent, delay: getComputedStyle(event.target as Element).animationDelay });
    });
  });
  let revision = 0; let requests = 0;
  const item = (id: string, nameSynthetic: string) => ({ id, nameSynthetic, period, ownership: 'other' });
  await page.route('**/api/v1/enterprises', route => {
    requests++;
    const items = [item('e1', '企业一'), item('e2', revision ? '企业二（更新）' : '企业二'), item('e3', '企业三')];
    if (revision) items.push(item('e4', '企业四'));
    return route.fulfill({ json: { items, nextCursor: null } });
  });
  await page.goto('/#reviewer');
  await page.getByRole('button', { name: '读取企业列表' }).click();
  await expect.poll(() => page.evaluate(() => (window as any).enterpriseAnimations.length)).toBe(3);
  await expect(page.locator('.reviewer-enterprises .is-entering')).toHaveCount(0);
  const initial = await page.evaluate(() => (window as any).enterpriseAnimations);
  expect(initial.map((entry: { delay: string }) => entry.delay)).toEqual(['0s', '0.08s', '0.16s']);
  await page.getByRole('button', { name: '读取企业列表' }).click();
  await expect.poll(() => requests).toBe(2);
  await page.waitForTimeout(500);
  expect(await page.evaluate(() => (window as any).enterpriseAnimations.length)).toBe(3);
  revision = 1;
  await page.getByRole('button', { name: '读取企业列表' }).click();
  await expect.poll(() => page.evaluate(() => (window as any).enterpriseAnimations.length)).toBe(5);
  const changed = await page.evaluate(() => (window as any).enterpriseAnimations.slice(3).map((entry: { text: string }) => entry.text));
  expect(changed[0]).toContain('企业二（更新）');
  expect(changed[1]).toContain('企业四');
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.reload();
  await page.getByRole('button', { name: '读取企业列表' }).click();
  await expect(page.locator('.reviewer-enterprises li')).toHaveCount(4);
  expect(await page.evaluate(() => (window as any).enterpriseAnimations.length)).toBe(0);
});

test('政策待遇关联历史版本条件、结果与金额，缺少待遇时保留资格树', async ({ page }) => {
  let enterprise: any;
  let withOutcomes = true;
  let requestedVersion: string | null = null;
  const condition = { id, title: '行业条件', expression: { op: 'manual_review', reason: '人工核查行业' }, sourceSpans: [ref] };
  const outcome = { outcomeId: 'outcome-1', title: '研发资助', description: '按政策规定给予资助', outcomeType: 'funding', when: { all: [id], any: [], none: [id] }, sourceSpans: [ref], relationship: 'exclusive', benefitAmount: '10000', benefitCap: '20000' };
  const result = { outcomeId: 'outcome-1', status: 'insufficient_evidence', conditions: [{ criterionId: id, result: 'insufficient_evidence' }], missing: [{ key: 'revenue', period }], policyAmount: '10000', policyCap: '20000', estimatedAmount: '9000', estimateNote: '估算仅供参考' };
  const runWithOutcomes = { ...run, assessments: [{ ...assessment, outcomes: [result], benefitSummary: '待遇待补充资料' }] };
  await page.route('**/api/v1/**', route => {
    const req = route.request(), url = new URL(req.url());
    if (url.pathname.endsWith('/auth/me')) return route.fallback();
    if (url.pathname.endsWith('/enterprises') && req.method() === 'POST') { const body = req.postDataJSON(); enterprise = { ...body, id, factVersion: 'abc', facts: body.facts }; return route.fulfill({ json: enterprise }); }
    if (url.pathname.endsWith(`/enterprises/${id}`)) return route.fulfill({ json: enterprise });
    if (url.pathname.endsWith('/policies')) return route.fulfill({ json: { items: [policy], nextCursor: null } });
    if (url.pathname.endsWith('/assessment-runs') || url.pathname.endsWith(`/assessment-runs/${rid}`)) return route.fulfill({ json: withOutcomes ? runWithOutcomes : run });
    if (url.pathname.endsWith(`/policies/${pid}`)) { requestedVersion = url.searchParams.get('version'); return route.fulfill({ json: { ...policy, criteria: [condition], ...(withOutcomes ? { outcomes: [outcome] } : {}) } }); }
    return route.abort();
  });
  await page.goto('/#enterprise'); await page.getByRole('button', { name: '保存当前样本' }).click();
  await page.getByRole('button', { name: '机会列表' }).click(); await page.getByRole('checkbox', { name: '选择分析' }).check();
  await page.getByRole('button', { name: '分析所选政策' }).click(); await page.getByRole('button', { name: '查看详情' }).click();
  const tree = page.getByRole('region', { name: '条件与政策待遇' });
  await expect(tree).toContainText('研发资助'); await expect(tree).toContainText('以下条件全部满足');
  await expect(tree).toContainText('以下情形均不能发生'); await expect(tree).toContainText('行业条件：还缺资料');
  await expect(tree).toContainText('以下为历史判断，依据已失效'); await expect(tree).toContainText('营业收入');
  await expect(tree).toContainText('政策标准金额：10000 元'); await expect(tree).toContainText('政策上限：20000 元');
  await expect(tree).toContainText('企业估算金额：9000 元'); await expect(tree.getByRole('link', { name: '待遇原文' })).toHaveAttribute('href', ref.sourceUrl);
  expect(requestedVersion).toBe('v1');
  await page.setViewportSize({ width: 1440, height: 900 });
  await tree.screenshot({ path: 'test-results/policy-outcomes-desktop.png' });
  await page.evaluate(() => { document.documentElement.dataset.theme = 'dark'; });
  await page.setViewportSize({ width: 320, height: 800 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
  await tree.screenshot({ path: 'test-results/policy-outcomes-mobile-dark.png' });
  withOutcomes = false;
  await page.getByRole('button', { name: '机会列表' }).click(); await page.getByRole('button', { name: '查看详情' }).click();
  await expect(page.getByRole('region', { name: '条件与政策待遇' })).toHaveCount(0);
  await expect(page.getByRole('region', { name: '资格逻辑树' })).toBeVisible();
});

for (const [status, label] of [['matched', '初步匹配'], ['not_matched', '暂不匹配'], ['insufficient_evidence', '还缺资料'], ['conflict', '待人工核对']] as const) test(`待遇状态如实展示：${status}`, async ({ page }) => {
  let enterprise: any;
  const condition = { id, title: '条件 A', expression: { op: 'manual_review', reason: '人工核查' }, sourceSpans: [ref] };
  const outcome = { outcomeId: 'o', title: '合成待遇', description: '测试说明', outcomeType: 'other', when: { all: [], any: [id], none: [] }, sourceSpans: [ref] };
  const result = { outcomeId: 'o', status, conditions: [], missing: [] };
  await page.route('**/api/v1/**', route => {
    const req = route.request(), url = new URL(req.url());
    if (url.pathname.endsWith('/auth/me')) return route.fallback();
    if (url.pathname.endsWith('/enterprises') && req.method() === 'POST') { const body = req.postDataJSON(); enterprise = { ...body, id, factVersion: 'abc', facts: body.facts }; return route.fulfill({ json: enterprise }); }
    if (url.pathname.endsWith(`/enterprises/${id}`)) return route.fulfill({ json: enterprise });
    if (url.pathname.endsWith('/policies')) return route.fulfill({ json: { items: [policy], nextCursor: null } });
    if (url.pathname.endsWith('/assessment-runs') || url.pathname.endsWith(`/assessment-runs/${rid}`)) return route.fulfill({ json: { ...run, assessments: [{ ...assessment, outcomes: [result] }] } });
    if (url.pathname.endsWith(`/policies/${pid}`)) return route.fulfill({ json: { ...policy, criteria: [condition], outcomes: [outcome] } });
    return route.abort();
  });
  await page.goto('/#enterprise'); await page.getByRole('button', { name: '保存当前样本' }).click();
  await page.getByRole('button', { name: '机会列表' }).click(); await page.getByRole('checkbox', { name: '选择分析' }).check();
  await page.getByRole('button', { name: '分析所选政策' }).click(); await page.getByRole('button', { name: '查看详情' }).click();
  const tree = page.getByRole('region', { name: '条件与政策待遇' });
  await expect(tree).toContainText(label); await expect(tree).toContainText('以下条件至少满足一项');
  await expect(tree).toContainText('条件 A');
});
