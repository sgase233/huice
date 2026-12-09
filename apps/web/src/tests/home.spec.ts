import { expect, test } from '@playwright/test';

test('功能插图按手动主题加载并预留空间', async ({ page }) => {
  const imagesRequested: string[] = [];
  page.on('request', request => { if (request.resourceType() === 'image' && request.url().includes('feature-') && request.url().includes('.webp')) imagesRequested.push(request.url()); });
  await page.emulateMedia({ colorScheme: 'light', reducedMotion: 'reduce' });
  await page.goto('/');
  const image = page.locator('.hd-feature-image img').first();
  await image.scrollIntoViewIfNeeded();
  await expect.poll(() => image.evaluate((el: HTMLImageElement) => el.complete && el.naturalWidth > 0)).toBe(true);
  await expect(image).toHaveAttribute('width', '1600');
  await expect(image).toHaveAttribute('height', '900');
  expect(await image.evaluate((el: HTMLImageElement) => el.currentSrc)).toContain('feature-agents-light-');
  expect(imagesRequested.some(url => /feature-.*-dark-/.test(url))).toBe(false);
  await page.getByRole('button', { name: '切换深色模式' }).click();
  await expect.poll(() => image.evaluate((el: HTMLImageElement) => el.currentSrc)).toContain('feature-agents-dark-');
  await expect.poll(() => image.evaluate((el: HTMLImageElement) => el.complete && el.naturalWidth > 0)).toBe(true);
  await page.getByRole('button', { name: '切换浅色模式' }).click();
  await expect.poll(() => image.evaluate((el: HTMLImageElement) => el.currentSrc)).toContain('feature-agents-light-');
});

test('进度线连接分割线并随滚动向右展开和回退', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.emulateMedia({ reducedMotion: 'no-preference', colorScheme: 'dark' });
  await page.goto('/');
  const track = page.locator('.hd-track');
  const features = page.locator('.hd-features');
  const boundary = await features.evaluate(el => el.getBoundingClientRect().top + scrollY);
  const focus = 900 * 0.48;
  const scroll = (y: number) => page.evaluate(y => scrollTo({ top: y, behavior: 'instant' }), y);
  const progress = (selector: string) => page.locator(selector).evaluate(el => Number(el.style.getPropertyValue('--progress')));
  await scroll(boundary - focus - 100);
  await expect.poll(() => progress('.hd-track')).toBeLessThan(1);
  await expect.poll(() => progress('.hd-features')).toBe(0);
  await scroll(boundary - focus + 112.5);
  await expect.poll(() => progress('.hd-track')).toBe(1);
  await expect.poll(() => progress('.hd-features')).toBeCloseTo(0.5, 2);
  const divider = await features.evaluate(el => ({ width: getComputedStyle(el, '::before').width, right: getComputedStyle(el, '::after').transform }));
  expect(parseFloat(divider.width)).toBe(await page.evaluate(() => document.documentElement.clientWidth));
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(await page.evaluate(() => document.documentElement.clientWidth));
  expect(divider.right).toBe(await page.locator('.hd-divider-progress-left').evaluate(el => getComputedStyle(el).transform));
  const lineEnd = await track.evaluate(el => el.getBoundingClientRect().top + 21 + parseFloat(el.style.getPropertyValue('--length')));
  expect(lineEnd).toBeCloseTo((await features.boundingBox())!.y, 0);
  await scroll(boundary - focus + 230);
  await expect.poll(() => progress('.hd-features')).toBe(1);
  expect((await features.boundingBox())!.y).toBeGreaterThan(72);
  await scroll(boundary - focus - 100);
  await expect.poll(() => progress('.hd-features')).toBe(0);
});

test('功能介绍与深浅色进度线适配', async ({ page }) => {
  await page.emulateMedia({ colorScheme: 'light' });
  await page.goto('/');
  const features = page.locator('.hd-feature');
  await expect(features).toHaveCount(3);
  for (const title of ['多智能体协作', '惠说惠做助手', '后台监管和审核']) {
    await expect(page.getByRole('heading', { name: title })).toBeVisible();
  }
  await expect(features.first().locator('h2')).toHaveCSS('color', 'rgb(167, 70, 11)');
  await page.getByRole('button', { name: '切换深色模式' }).click();
  await expect(features.first().locator('h2')).toHaveCSS('color', 'rgb(255, 171, 114)');
  await expect(page.locator('.hd-marker').last()).toHaveCSS('border-top-color', 'rgb(146, 146, 146)');
  await expect(page.getByText(/信息录入更轻松/)).toBeVisible();
  await page.setViewportSize({ width: 320, height: 700 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

for (const [width, height, bar] of [[1440, 900, 72], [2520, 1200, 72]]) {
  test(`封面与时间线可随滚动往返 · ${width}`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await page.goto('/');
    const cover = page.locator('.hd-cover');
    await expect(cover).toHaveCSS('height', height + 'px');
    await expect.poll(() => page.locator('.hd-photo img').evaluate(el => (el as HTMLImageElement).naturalWidth)).toBeGreaterThan(0);
    const scroll = (y: number) => page.evaluate(y => scrollTo({ top: y, behavior: 'instant' }), y);
    const photo = page.locator('.hd-photo');
    expect(await photo.boundingBox()).toEqual({ x: 0, y: 0, width, height });
    await expect(page.locator('.hd-nav')).toHaveCSS('border-bottom-width', '0px');
    const pills = page.locator('.hd-nav nav a');
    const initialButtons = await pills.evaluateAll(links => links.map(link => link.getBoundingClientRect().toJSON()));
    expect(initialButtons[0].height).toBe(initialButtons[1].height);
    for (const link of await pills.all()) await expect(link).toHaveCSS('border-radius', '99px');
    await scroll((height - bar) / 2);
    await expect.poll(() => photo.evaluate(el => Number(getComputedStyle(el).opacity))).toBeCloseTo(0.5, 2);
    await expect.poll(() => cover.evaluate(el => el.clientHeight)).toBeLessThan(height - 100);
    expect(await cover.evaluate(el => el.clientHeight)).toBeGreaterThan(bar);
    await page.locator('.hd-evidence').scrollIntoViewIfNeeded();
    await expect(cover).toHaveCSS('height', bar + 'px');
    await expect(photo).toHaveCSS('opacity', '0');
    await expect(cover).toHaveCSS('background-color', 'rgb(242, 138, 66)');
    expect(await pills.evaluateAll(links => links.map(link => link.getBoundingClientRect().toJSON()))).toEqual(initialButtons);
    await expect.poll(() => page.locator('.hd-marker[data-reached]').count()).toBeGreaterThan(1);
    await page.locator('footer').scrollIntoViewIfNeeded();
    await expect(page.getByText('让政策信息更清晰，让每一步核对有迹可循。')).toBeInViewport();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await scroll(0);
    await expect(photo).toHaveCSS('opacity', '1');
    await expect(cover).toHaveCSS('height', height + 'px');
  });
}

test('减少动态效果，深色主题与认证入口', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce', colorScheme: 'dark' });
  await page.route('**/api/v1/auth/me', route => route.fulfill({ status: 401, json: { error: { code: 'UNAUTHENTICATED', message: '需要登录', details: {} } } }));
  await page.goto('/');
  await page.reload();
  await expect(page.locator('.hd-cover')).toHaveCSS('position', 'relative');
  await expect(page.locator('.hd')).toHaveCSS('background-color', 'rgb(23, 23, 23)');
  for (const label of ['登录', '注册']) {
    await page.getByRole('link', { name: label, exact: true }).click();
    await expect(page.getByRole('heading', { name: label, exact: true })).toBeVisible();
    await page.goBack();
    await expect(page.getByRole('heading', { name: /看懂政策/ })).toBeVisible();
  }
  await page.route('**/api/v1/auth/me', route => route.fulfill({ json: { user: { id: 'example', username: 'example', role: 'enterprise', enterpriseId: null }, csrfToken: 'test-example-token', expiresAt: '2030-01-01T00:00:00Z' } }));
  await page.getByRole('link', { name: '注册', exact: true }).click();
  await expect(page.getByRole('button', { name: '账号与退出' })).toBeVisible();
});

test('标题逐行入场，切换主题保留滚动位置并与首页共享偏好', async ({ page }) => {
  await page.emulateMedia({ colorScheme: 'light', reducedMotion: 'no-preference' });
  await page.goto('/');
  const lines = page.locator('.hd h1 .home-reveal-line > span');
  await expect(lines.first()).toHaveCSS('animation-name', 'home-text-reveal');
  await expect(lines.first()).toHaveCSS('animation-duration', '1.6s');
  await expect(lines.last()).toHaveCSS('animation-delay', '0.2s');
  async function expectCoverPalette(ink: string, buttonText: string) {
    for (const selector of ['.hd-kicker', '.hd h1', '.hd-lead', '.hd-brand', '.hd-brand b']) {
      await expect(page.locator(selector)).toHaveCSS('color', ink);
    }
    for (const link of await page.locator('.hd-nav nav a').all()) {
      await expect(link).toHaveCSS('background-color', ink);
      await expect(link).toHaveCSS('color', buttonText);
    }
  }
  await expectCoverPalette('rgb(23, 23, 23)', 'rgb(255, 255, 255)');
  await page.evaluate(() => scrollTo({ top: 240, behavior: 'instant' }));
  await page.getByRole('button', { name: '切换深色模式' }).click();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await expectCoverPalette('rgb(245, 245, 245)', 'rgb(23, 23, 23)');
  expect(await page.evaluate(() => scrollY)).toBe(240);
  await page.reload();
  await expect(page.locator('.hd-sheet').first()).toHaveCSS('background-color', 'rgb(37, 37, 37)');
  await page.locator('.hd-brand').click();
  await expect(page.getByRole('button', { name: '切换浅色模式' })).toBeVisible();
  await page.goto('/');
  await page.getByRole('button', { name: '切换浅色模式' }).click();
  await expect(page.locator('.hd')).toHaveCSS('background-color', 'rgb(255, 255, 255)');
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await expect(lines.first()).toHaveCSS('animation-name', 'none');
});

test('旧固定样例地址不再打开样例工作台', async ({ page }) => {
  await page.goto('/?mode=demo');
  await expect(page.getByRole('heading', { name: /看懂政策/ })).toBeVisible();
  await expect(page.getByText('静态合成演示 · 未进行真实资格判断')).toHaveCount(0);
  await page.route('**/api/v1/auth/me', route => route.fulfill({ status: 401, json: { error: { code: 'UNAUTHENTICATED', message: '需要登录', details: {} } } }));
  await page.goto('/?mode=demo#enterprise');
  await expect(page.getByRole('heading', { name: '登录', exact: true })).toBeVisible();
});

for (const path of ['/', '/demo/home']) {
  test(`公开首页与手机账号入口 · ${path}`, async ({ page }) => {
    const requests: string[] = [];
    page.on('request', request => {
      if (request.url().includes('/api/v1/')) requests.push(request.url());
    });
    await page.setViewportSize({ width: 320, height: 700 });
    await page.goto(path);
    await expect(page.getByRole('heading', { name: /看懂政策/ })).toBeVisible();
    for (const name of ['登录', '注册']) {
      await expect(page.getByRole('link', { name, exact: true })).toBeInViewport();
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    expect(requests).toEqual([]);
  });
}

for (const id of ['how-it-works', 'about']) {
  test(`正式首页保留旧锚点 · ${id}`, async ({ page }) => {
    await page.goto('/#' + id);
    await expect(page.locator('#' + id)).toBeInViewport();
  });
}
