import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { estimationRoutes } from './fixtures/estimationRoutes';
import { loginAs, mockApi, type MockApiHandle, type Role } from './fixtures/mockApi';

let api: MockApiHandle;
const open = async (page: Page, path: string, role: Role = 'admin', extra = {}) => {
  api = await mockApi(page, { ...estimationRoutes, ...extra });
  await loginAs(page, role);
  await page.goto(path);
};
const noOverflow = async (page: Page) =>
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
const accessible = async (page: Page) => {
  // Something half faded in measures as low contrast, so let transitions finish first. Endless ones (spinners) are left out.
  await page.evaluate(() =>
    Promise.allSettled(
      document.getAnimations().filter((a) => a.effect?.getComputedTiming().endTime !== Infinity).map((a) => a.finished),
    ),
  );
  const { violations } = await new AxeBuilder({ page }).analyze();
  expect(violations.filter((v) => ['serious', 'critical'].includes(v.impact ?? '')).map((v) => `${v.id}: ${v.nodes[0]?.html}`)).toEqual([]);
};
const sent = (page: Page, method: string, end: string) => page.waitForRequest((r) => r.method() === method && r.url().endsWith(end));

test.afterEach(() => expect(api.unmatched).toEqual([]));

test.describe('My Work', () => {
  test('approves ticked items and says which ones could not be approved', async ({ page }) => {
    await open(page, '/my-work');
    await expect(page.getByRole('heading', { name: 'To approve (2)' })).toBeVisible();
    await expect(page.getByText('Reason: Quote is out of date')).toBeVisible();
    await expect(page.getByRole('link', { name: '1.4 Landscaping' })).toHaveAttribute('href', '/projects/1?wbs=4');
    await noOverflow(page);
    await accessible(page);
    await expect(page.getByRole('button', { name: 'Approve' })).toBeDisabled();
    await page.getByRole('button', { name: 'Select all' }).click();
    const request = sent(page, 'POST', '/approvals/bulk');
    await page.getByRole('button', { name: 'Approve 2' }).click();
    expect((await request).postDataJSON()).toMatchObject({ action: 'approve', wbs_ids: [1, 2] });
    await expect(page.getByText('1.2 Piling: This item is no longer waiting for approval')).toBeVisible();
  });

  test('rejecting needs a reason', async ({ page }) => {
    await open(page, '/my-work', 'manager');
    await page.getByLabel('Select 1.1 Site establishment').check();
    await page.getByRole('button', { name: 'Reject' }).click();
    const dialog = page.getByRole('dialog');
    await expect(dialog.getByRole('button', { name: 'Reject' })).toBeDisabled();
    await dialog.getByLabel('Reason').fill('Rates are old');
    const request = sent(page, 'POST', '/approvals/bulk');
    await dialog.getByRole('button', { name: 'Reject' }).click();
    expect((await request).postDataJSON()).toEqual({ action: 'reject', wbs_ids: [1], comment: 'Rates are old' });
  });

  test('estimators do not see the approval queue', async ({ page }) => {
    await open(page, '/my-work', 'user');
    await expect(page.getByRole('heading', { name: 'Returned to me (1)' })).toBeVisible();
    await expect(page.getByRole('heading', { name: /To approve/ })).toHaveCount(0);
  });
});

test.describe('WBS items', () => {
  test('the first item can be added to an empty project', async ({ page }) => {
    await open(page, '/projects/1', 'user', { 'GET /projects/1/wbs/tree': { items: [], total: 0 }, 'GET /projects/1/wbs/12/assignments': { items: [], total: 0 } });
    await page.getByRole('button', { name: 'Add first item' }).click();
    const dialog = page.getByRole('dialog');
    await dialog.getByRole('button', { name: 'Add' }).click();
    await expect(dialog.getByText('Enter a title.')).toBeVisible();
    await dialog.getByLabel('Title').fill('Drainage');
    const request = sent(page, 'POST', '/projects/1/wbs');
    await dialog.getByRole('button', { name: 'Add' }).click();
    expect((await request).postDataJSON()).toEqual({ wbs_title: 'Drainage', parent_id: null });
    await expect(page.getByText('Item added')).toBeVisible();
  });

  test('viewers cannot add, edit or delete items', async ({ page }) => {
    await open(page, '/projects/1?wbs=11', 'viewer');
    await expect(page.getByRole('tab', { name: 'Basis' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Item actions' })).toHaveCount(0);
    await expect(page.getByRole('button', { name: 'Add item' })).toHaveCount(0);
  });

  test('an item can be edited, moved and deleted from its menu', async ({ page }) => {
    await open(page, '/projects/1?wbs=11', 'user');
    const menu = page.getByRole('button', { name: 'Item actions' });
    await menu.click();
    await page.getByRole('menuitem', { name: 'Edit or move to another item' }).click();
    await expect(page.getByText(/The next import will restore/)).toBeVisible();
    await page.getByRole('dialog').getByLabel('Title').fill('Footings');
    const put = sent(page, 'PUT', '/projects/1/wbs/11');
    await page.getByRole('dialog').getByRole('button', { name: 'Save' }).click();
    expect((await put).postDataJSON()).toEqual({ wbs_title: 'Footings' });
    await expect(page.getByRole('dialog', { name: 'Edit WBS item' })).toHaveCount(0);

    await menu.click();
    const move = sent(page, 'POST', '/wbs/11/reorder');
    await page.getByRole('menuitem', { name: 'Move down' }).click();
    expect((await move).postDataJSON()).toEqual({ direction: 'down' });

    await menu.click();
    await page.getByRole('menuitem', { name: 'Delete' }).click();
    const del = sent(page, 'DELETE', '/projects/1/wbs/11');
    await page.getByRole('button', { name: 'Delete', exact: true }).click();
    await del;
    await expect(page.getByText('Item deleted')).toBeVisible();
  });

  test('the basis of estimate is saved on its own tab', async ({ page }) => {
    await open(page, '/projects/1?wbs=11', 'user');
    await page.getByRole('tab', { name: 'Basis' }).click();
    await page.getByLabel('Assumptions').fill('Rock below 2 m');
    const put = sent(page, 'PUT', '/projects/1/wbs/11');
    await page.getByRole('button', { name: 'Save basis' }).click();
    expect((await put).postDataJSON()).toEqual({ requirements: null, assumptions: 'Rock below 2 m', basis_sources: null });
    await expect(page.getByRole('button', { name: 'Save basis' })).toBeDisabled();
    await accessible(page);
  });
});

test.describe('assignments', () => {
  test('quantity and rate fill the costs, keeping the range', async ({ page }) => {
    await open(page, '/projects/1?wbs=11', 'user');
    await page.getByRole('button', { name: 'Edit assignment ENG' }).click();
    const dialog = page.getByRole('dialog');
    await dialog.getByLabel('Quantity').fill('4');
    await expect(dialog.getByLabel('Likely Estimate')).toHaveValue('400');
    await expect(dialog.getByLabel('Best Estimate')).toHaveValue('200');
    await expect(dialog.getByLabel('Worst Estimate')).toHaveValue('800');
    const put = sent(page, 'PUT', '/assignments/1');
    await dialog.getByRole('button', { name: /Save|Update/ }).click();
    expect((await put).postDataJSON()).toMatchObject({ quantity: 4, unit: 'day', unit_rate: 100, likely_estimate: 400 });
  });

  test('rows copied from a spreadsheet are pasted and sent together', async ({ page }) => {
    await open(page, '/projects/1?wbs=11', 'user');
    await page.getByRole('button', { name: 'Add several' }).click();
    const dialog = page.getByRole('dialog');
    await dialog.getByLabel('Resource, row 1', { exact: true }).evaluate((el) => {
      const data = new DataTransfer();
      data.setData('text/plain', 'ENG\tACME\t\t\t2\tday\t$1,000\nEngineer\t\t\t\t\t\t\t100\t150\t300');
      el.dispatchEvent(new ClipboardEvent('paste', { clipboardData: data, bubbles: true, cancelable: true }));
    });
    await noOverflow(page);
    await accessible(page);
    const post = sent(page, 'POST', '/assignments/bulk');
    await dialog.getByRole('button', { name: 'Add 2 assignments' }).click();
    expect((await post).postDataJSON().items).toMatchObject([
      { resource_code: 'ENG', supplier_code: 'ACME', quantity: 2, unit_rate: 1000, likely_estimate: 2000 },
      { resource_code: 'ENG', best_estimate: 100, likely_estimate: 150, worst_estimate: 300 },
    ]);
    await expect(page.getByText('2 assignments added')).toBeVisible();
  });

  test('server errors point to the row on screen, even after a blank row', async ({ page }) => {
    await open(page, '/projects/1?wbs=11', 'user');
    await page.route('**/assignments/bulk', (route) =>
      route.request().method() === 'OPTIONS'
        ? route.fallback()
        : route.fulfill({
            status: 422,
            headers: { 'access-control-allow-origin': '*' },
            json: { detail: { message: 'Nothing saved', errors: [{ row: 1, field: 'resource_code', message: 'Unknown resource' }] } },
          }),
    );
    await page.getByRole('button', { name: 'Add several' }).click();
    await page.getByLabel('Resource, row 3', { exact: true }).fill('NOPE');
    await page.getByRole('button', { name: 'Add 1 assignment' }).click();
    await expect(page.getByRole('alert').filter({ hasText: 'Row 3, Resource: Unknown resource' })).toBeVisible();
    await expect(page.getByLabel('Resource, row 3', { exact: true })).toHaveAttribute('aria-invalid', 'true');
  });

  test('an assignment can be duplicated', async ({ page }) => {
    await open(page, '/projects/1?wbs=11', 'user');
    const post = sent(page, 'POST', '/wbs/11/assignments');
    await page.getByRole('button', { name: 'Duplicate assignment ENG' }).click();
    expect((await post).postDataJSON()).toMatchObject({ resource_code: 'ENG', supplier_code: 'ACME', likely_estimate: 200, quantity: 2 });
  });
});

test.describe('changes', () => {
  test('compares the latest snapshot with the current estimate', async ({ page }) => {
    await open(page, '/projects/1?tab=changes');
    await expect(page.getByText('+$20,000', { exact: true })).toBeVisible();
    await expect(page.getByText('1.2 Piling')).toBeVisible();
    await noOverflow(page);
    await accessible(page);
    await page.getByRole('button', { name: 'Save snapshot' }).click();
    await page.getByLabel('Name').fill('Final offer');
    const post = sent(page, 'POST', '/projects/1/snapshots');
    await page.getByRole('dialog').getByRole('button', { name: 'Save' }).click();
    expect((await post).postDataJSON()).toEqual({ name: 'Final offer' });
    await expect(page.getByText('Snapshot saved')).toBeVisible();
  });
});
