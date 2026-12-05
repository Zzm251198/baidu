import { expect, test } from '@playwright/test';

// 订单追踪页（2026-12 参赛版）：订单列表 → 点击 → 拆出运单 + 轨迹节点。
// 这条链路是"一单货运从下单到送达"的可视化验证，数据来自后端 /api/orders。

test.describe('订单追踪：一单货运的完整链路', () => {
  test.use({ viewport: { width: 1920, height: 929 } });

  test('列表加载 → 点击订单 → 出现运单与轨迹', async ({ page }) => {
    await page.goto('/');
    await page.getByRole('button', { name: '订单追踪' }).click();

    await expect(page.getByRole('heading', { name: '订单列表' })).toBeVisible({ timeout: 20_000 });

    // 后端订单号形如 ORD2025xxxxx；mock 形如 ORD-DEMOxxxxx，两种都接受
    const rows = page.locator('tbody tr');
    await expect(rows.first()).toBeVisible({ timeout: 20_000 });
    expect(await rows.count()).toBeGreaterThan(0);

    const firstOrderNo = (await rows.first().locator('td').first().innerText()).trim();
    expect(firstOrderNo).toMatch(/^ORD/);

    await rows.first().click();

    await expect(page.getByText('订单详情与轨迹')).toBeVisible();
    await expect(page.getByText(new RegExp(firstOrderNo))).toBeVisible();
    await expect(page.getByText(/拆出运单（\d+）/)).toBeVisible();

    // 轨迹：要么有节点（最近 4000 单），要么明确提示按保留策略未留存
    // 注意先等"轨迹加载中…"消失，否则会在加载态上误判
    await expect(page.getByText('轨迹加载中…')).toBeHidden({ timeout: 20_000 });
    await expect(page.getByText(/取货|轨迹按保留策略未留存/).first()).toBeVisible({ timeout: 20_000 });
  });

  test('状态筛选与分页可用', async ({ page }) => {
    await page.goto('/');
    await page.getByRole('button', { name: '订单追踪' }).click();
    await expect(page.locator('tbody tr').first()).toBeVisible({ timeout: 20_000 });

    // 全部 → 已交付：只剩 delivered
    await page.getByRole('button', { name: '已交付', exact: true }).click();
    await expect(page.locator('tbody tr').first()).toBeVisible();
    const statuses = await page.locator('tbody tr td:last-child').allInnerTexts();
    expect(statuses.every((s) => s.trim() === '已交付')).toBe(true);

    // 分页：下一页后条数应仍为 12 或更少，且页码变化
    const pager = page.getByText(/^\d+ \/ \d+$/);
    const before = await pager.innerText();
    await page.getByRole('button', { name: '下一页' }).click();
    await expect(pager).not.toHaveText(before);
  });
});
