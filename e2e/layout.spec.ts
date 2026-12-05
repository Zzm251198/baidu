/**
 * 端到端（E2E）测试：真开一个 Chrome，真的点按钮、真的看页面。
 *
 * 为什么非要有这一层：前面 122 个前端单测都是在"内存里算数"，它们能证明
 * "聚合结果对"，但证明不了"页面上没有溢出滚动条""点下拉框数字真的会变"。
 * 只有把浏览器跑起来才测得到。
 *
 * 覆盖你验证基线里唯一还没被自动化的两条：
 *   1. 布局：1920×929 下一屏，不出现纵向滚动
 *   2. 交互：数据页 494 → 32（线路）→ 6（品类）→ 2（月份）
 *
 * 注意：这几个数字在 mock 与 http 两种数据源下都成立（620/32/6/2 只取决于
 * 线网结构，与随机权重无关），所以断言可以写死。
 */
import { expect, test, type Page } from '@playwright/test';

const VIEWPORT = { width: 1920, height: 929 };

/** 纵向是否出现滚动条（允许 1px 的取整误差） */
async function overflowY(page: Page): Promise<number> {
  return page.evaluate(() => {
    const el = document.documentElement;
    return Math.max(
      el.scrollHeight - el.clientHeight,
      document.body.scrollHeight - document.body.clientHeight
    );
  });
}

/** 等首屏数据渲染完：KPI 卡片出现即视为数据到位 */
async function waitForDashboard(page: Page): Promise<void> {
  await page.goto('/', { waitUntil: 'domcontentloaded' });
  await expect(page.getByText('192 辆')).toBeVisible({ timeout: 30_000 });
  // 图表用 canvas 渲染，给它一点时间稳定布局高度
  await page.waitForTimeout(2500);
}

test.describe('布局：1920×929 一屏', () => {
  test.use({ viewport: VIEWPORT });

  test('监控页首屏完整：KPI 与地图在视口内，无横向溢出', async ({ page }) => {
    await waitForDashboard(page);

    // 2026-11 布局重排为仪表盘纵向流（KPI 全宽 / 地图全宽 / 底部三面板横排）：
    // 页面允许纵向滚动，锁定的红线改为——首屏必须完整装下 KPI 行与地图（演示第一眼），
    // 且不出现横向滚动条（纵向滚动属于设计，横向溢出才是布局坏了）
    const firstScreen = await page.evaluate(() => {
      const kpi = document.querySelector('.stat-card') as HTMLElement | null;
      const mapTitle = [...document.querySelectorAll('span')].find((el) => el.textContent.trim() === '深圳轨道物流线网图');
      const overflowX = Math.max(
        document.documentElement.scrollWidth - document.documentElement.clientWidth,
        document.body.scrollWidth - document.body.clientWidth
      );
      return {
        kpiVisible: !!kpi && kpi.getBoundingClientRect().bottom <= window.innerHeight,
        mapTitleVisible: !!mapTitle && mapTitle.getBoundingClientRect().top < window.innerHeight,
        overflowX
      };
    });
    expect(firstScreen.kpiVisible, 'KPI 卡应在首屏内完整可见').toBe(true);
    expect(firstScreen.mapTitleVisible, '地图应在首屏内开始呈现').toBe(true);
    expect(firstScreen.overflowX, `监控页横向溢出了 ${firstScreen.overflowX}px`).toBeLessThanOrEqual(1);

    // 底部三面板在滚动后可见（异常监控/吞吐/电量横排）
    await page.evaluate(() => {
      const panel = [...document.querySelectorAll('section')].find((s) => s.textContent.includes('异常监控'));
      panel?.scrollIntoView({ block: 'center' });
    });
    await expect(page.getByText('热门站点吞吐量')).toBeVisible();
    await expect(page.getByText('小车电量监控')).toBeVisible();

    await page.screenshot({ path: 'test-results/monitor-1920x929.png', fullPage: false });
  });

  test('数据页与仿真页同样不溢出', async ({ page }) => {
    await waitForDashboard(page);

    await page.getByRole('button', { name: '货运数据' }).click();
    await expect(page.getByText(/命中 \d+ 条运单/)).toBeVisible({ timeout: 20_000 });
    await page.waitForTimeout(1500);
    expect(await overflowY(page), '数据页纵向溢出').toBeLessThanOrEqual(1);

    await page.getByRole('button', { name: '仿真模拟' }).click();
    await expect(page.getByText('仿真参数配置')).toBeVisible({ timeout: 20_000 });
    await page.waitForTimeout(1500);
    expect(await overflowY(page), '仿真页纵向溢出').toBeLessThanOrEqual(1);

    await page.screenshot({ path: 'test-results/simulation-1920x929.png', fullPage: false });
  });
});

test.describe('监控页 KPI 口径', () => {
  test.use({ viewport: VIEWPORT });

  test('四个卡片读的是同一份数据，且 248 与 186 不会被混为一谈', async ({ page }) => {
    await waitForDashboard(page);

    const text = await page.locator('body').innerText();

    expect(text).toContain('192 辆'); // 活跃运输小车
    expect(text).toContain('在线 250 台中的 192 台'); // 明确区分「在线总数」与「在任务数」
    expect(text).toContain('来自 11810 条运单');
    expect(text).toContain('16 条'); // 纳入建模线路（纯地铁口径）
    expect(text).toMatch(/\d+(\.\d+)? 分钟/); // 平均运输时效（随数据变化）
    // 异常数 = 3 条种子异常 + 10 条动态规则（负载率 5 + 低电量 5）
    // 用正则卡边界：toContain('3 个异常') 会被 "12 个异常" 子串命中，是假通过
    expect(text).toMatch(/(^|[^0-9])12 个异常/);
  });

  test('页面没有未捕获的 JS 异常', async ({ page }) => {
    const errors: string[] = [];
    page.on('pageerror', (error) => errors.push(String(error)));

    await waitForDashboard(page);
    await page.getByRole('button', { name: '货运数据' }).click();
    await page.waitForTimeout(1500);
    await page.getByRole('button', { name: '仿真模拟' }).click();
    await page.waitForTimeout(1500);

    expect(errors, `页面抛出未捕获异常：${errors.join(' | ')}`).toEqual([]);
  });
});

test.describe('数据页筛选器：五个都真生效', () => {
  test.use({ viewport: VIEWPORT });

  test('下钻链路 11810 → 768 → 156 → 13', async ({ page }) => {
    await waitForDashboard(page);
    await page.getByRole('button', { name: '货运数据' }).click();

    const selects = page.locator('select');
    await expect(selects).toHaveCount(5);
    await expect(page.getByText('命中 11810 条运单')).toBeVisible({ timeout: 20_000 });

    // 1) 选线路：11810 → 768（8 个站 × 12 个月 × 8 单/月）
    await selects.nth(0).selectOption({ label: '地铁1号线(罗宝线)' });
    await expect(page.getByText('命中 768 条运单')).toBeVisible();
    await expect(page.getByText('覆盖车站 8 个')).toBeVisible();

    // 2) 再选品类：768 → 156
    await selects.nth(3).selectOption({ label: '生鲜食品' });
    await expect(page.getByText('命中 156 条运单')).toBeVisible();
    await expect(page.getByText('覆盖车站 8 个')).toBeVisible();

    // 3) 再选月份：156 → 13
    await selects.nth(2).selectOption({ label: '2025年1月' });
    await expect(page.getByText('命中 13 条运单')).toBeVisible();
    await expect(page.getByText('覆盖车站 8 个')).toBeVisible();

    // 4) 只复位线路：品类与月份仍然生效，所以条数应变多，而不是残留 2 条
    await selects.nth(0).selectOption({ label: '全部线路' });
    const afterReset = await page.getByText(/命中 \d+ 条运单/).first().innerText();
    const count = Number(afterReset.match(/命中\s*(\d+)\s*条/)?.[1] ?? '-1');
    expect(count, `复位线路后条数应回升，实际是 ${afterReset}`).toBeGreaterThan(13);
  });

  test('车站筛选独立生效：1 号线的机场东站有 96 单（1 站 × 12 月 × 8 单/月）', async ({ page }) => {
    await waitForDashboard(page);
    await page.getByRole('button', { name: '货运数据' }).click();

    const selects = page.locator('select');
    await selects.nth(0).selectOption({ label: '地铁1号线(罗宝线)' });
    await expect(page.getByText('命中 768 条运单')).toBeVisible();

    // 注意：数据只覆盖每条线的前 8 站，所以 1 号线能选的站是
    // 机场东 / 后瑞 / 固戍 / 西乡 / 坪洲 / 宝体 / 宝安中心 / 新安，
    // 罗湖是第 30 站、没有运单，不在下拉里。
    await selects.nth(1).selectOption({ label: '机场东' });
    await expect(page.getByText('命中 96 条运单')).toBeVisible();
    await expect(page.getByText('覆盖车站 1 个')).toBeVisible();
  });
});

/**
 * 地图视觉增强层（网格 / 暗角 / 标注）。
 *
 * 背景：百度地铁图 SDK 只渲染 SVG 示意图，没有任何地理底图，
 * 深色主题下容易被误认为"底图没加载"。我们叠了一层纯 CSS 的观感增强层。
 *
 * 这组测试守的唯一红线是：视觉层绝不能挡住鼠标事件。
 * 一旦有人给它加了 pointer-events: auto，站点就点不动了——而这种回归
 * 单测和肉眼都发现不了。
 */
test.describe('地图视觉增强层：只画不挡', () => {
  test.use({ viewport: VIEWPORT });

  test('网格 / 暗角 / 标注都在，且全部 pointer-events: none', async ({ page }) => {
    await waitForDashboard(page);

    await expect(page.getByText('真实地理底图 · 百度地图')).toBeVisible();

    const layers = await page.evaluate(() => {
      const pick = (selector: string) => {
        const el = document.querySelector(selector) as HTMLElement | null;
        if (!el) return null;
        const rect = el.getBoundingClientRect();
        return {
          pointerEvents: getComputedStyle(el).pointerEvents,
          width: Math.round(rect.width),
          height: Math.round(rect.height)
        };
      };
      return {
        grid: pick('.subway-map-grid'),
        vignette: pick('.subway-map-vignette'),
        caption: pick('.subway-map-caption')
      };
    });

    expect(layers.grid, '网格层必须存在').not.toBeNull();
    expect(layers.vignette, '暗角层必须存在').not.toBeNull();

    for (const [name, layer] of Object.entries(layers)) {
      expect(layer, `${name} 层缺失`).not.toBeNull();
      expect(layer!.pointerEvents, `${name} 层会挡住点击`).toBe('none');
    }

    // 网格与暗角要铺满地图区域（不是缩成一个小方块）
    expect(layers.grid!.width).toBeGreaterThan(300);
    expect(layers.grid!.height).toBeGreaterThan(300);
    expect(layers.vignette!.width).toBeGreaterThan(300);
  });
});
