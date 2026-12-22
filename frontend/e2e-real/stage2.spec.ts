/**
 * Real-API check for stage 2: a project estimated from nothing, with no schedule import. Items, bulk entry from a
 * spreadsheet, basis, rejection with a reason, My Work, bulk approval, snapshots. No mocks. Adds its own project.
 */
import { test, expect, type Page } from '@playwright/test';
import { readFileSync } from 'node:fs';
import path from 'node:path';

const SEED = JSON.parse(readFileSync(path.resolve(process.cwd(), '..', 'scripts', 'seed_smoke_data.json'), 'utf8'));
const API = process.env.SMOKE_API_URL ?? 'http://localhost:8010/api/v1';
// Earlier specs reset the seeded user's password, so this one makes its own estimator.
const estimator = { username: `estimator_${Date.now()}`, password: 'Estimator#2026', role: 'user' };
const user = (role: string) => (role === 'user' ? estimator : SEED.users.find((u: { role: string }) => u.role === role));
const shot = (page: Page, name: string) => page.screenshot({ path: `e2e-real/__screenshots__/stage2-${name}.png` });

async function login(page: Page, role: string) {
  await page.goto('/login');
  await page.evaluate(() => localStorage.clear());
  await page.goto('/login');
  await page.getByLabel('Username').fill(user(role).username);
  await page.getByLabel('Password', { exact: true }).fill(user(role).password);
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page.getByRole('heading', { name: 'Dashboard', level: 1 })).toBeVisible();
}
const api = async (page: Page, method: 'get' | 'post', url: string, data?: object) => {
  const token = await page.evaluate(() => localStorage.getItem('access_token'));
  const response = await page.request[method](`${API}${url}`, { headers: { Authorization: `Bearer ${token}` }, data });
  expect(response.ok(), `${method} ${url}: ${response.status()} ${await response.text()}`).toBe(true);
  return response.json();
};
async function addItem(page: Page, title: string) {
  const dialog = page.getByRole('dialog', { name: 'Add WBS item' });
  await dialog.getByLabel('Title').fill(title);
  await dialog.getByRole('button', { name: 'Add', exact: true }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByRole('heading', { name: title })).toBeVisible();
}

test('a project is built, estimated, sent back, approved and compared without an import', async ({ page }) => {
  test.setTimeout(150_000);
  await login(page, 'admin');
  await api(page, 'post', '/admin/users', { ...estimator, email: `${estimator.username}@example.com`, full_name: 'Test Estimator' });
  const project = await api(page, 'post', '/projects', { project_name: `Built by hand ${Date.now()}` });
  const resources = (await api(page, 'get', '/admin/resources')).items as { resource_code: string; description: string }[];
  const url = `/projects/${project.id}`;

  await page.goto(url);
  await page.getByRole('button', { name: 'Add first item' }).click();
  await addItem(page, 'Civil works');
  await page.getByRole('button', { name: 'Item actions' }).click();
  await page.getByRole('menuitem', { name: 'Add sub-item' }).click();
  await addItem(page, 'Piling');

  // Paste three columns out of order with headings, one row with an unknown resource
  await page.getByRole('button', { name: 'Add several' }).click();
  const dialog = page.getByRole('dialog', { name: 'Add several assignments' });
  await dialog.getByLabel('Resource, row 1', { exact: true }).evaluate((el, codes) => {
    const data = new DataTransfer();
    data.setData('text/plain', `Quantity\tRate\tResource\n10\t$1,000\t${codes[0]}\n2\t500\tNO-SUCH-CODE`);
    el.dispatchEvent(new ClipboardEvent('paste', { clipboardData: data, bubbles: true, cancelable: true }));
  }, [resources[0].description]);
  await dialog.getByRole('button', { name: 'Add 2 assignments' }).click();
  await expect(dialog.getByRole('alert')).toContainText('Row 2, Resource');
  await shot(page, 'bulk-error');
  await dialog.getByLabel('Resource, row 2', { exact: true }).fill(resources[1].resource_code);
  await dialog.getByRole('button', { name: 'Add 2 assignments' }).click();
  await expect(page.getByText('2 assignments added')).toBeVisible();

  // The parent shows what is under it
  const summaries = (await api(page, 'get', `${url}/estimation`)).wbs_summaries as { wbs_id: number; wbs_title: string; rollup_pert_estimate: number }[];
  const piling = summaries.find((s) => s.wbs_title === 'Piling');
  expect(summaries.map((s) => [s.wbs_title, s.rollup_pert_estimate])).toEqual([['Civil works', 11000], ['Piling', 11000]]);
  await expect(page.getByText('$11,000', { exact: true })).not.toHaveCount(0);

  await page.getByRole('tab', { name: 'Basis' }).click();
  await page.getByLabel('Assumptions').fill('Dry ground');
  await page.getByRole('button', { name: 'Save basis' }).click();
  await expect(page.getByText('Basis of estimate saved')).toBeVisible();

  await page.getByRole('tab', { name: 'Changes' }).click();
  await page.getByRole('button', { name: 'Save snapshot' }).click();
  await page.getByLabel('Name').fill('First pass');
  await page.getByRole('dialog').getByRole('button', { name: 'Save' }).click();
  await expect(page.getByText('Nothing changed between these two')).toBeVisible();

  // An estimator submits; the manager sends it back with a reason; the estimator sees why
  await login(page, 'user');
  await api(page, 'post', `${url}/wbs/${piling?.wbs_id}/approval`, { action: 'submit' });
  await login(page, 'manager');
  await page.goto('/my-work');
  await page.getByLabel('Select 1.1 Piling').check();
  await page.getByRole('button', { name: 'Reject' }).click();
  await page.getByLabel('Reason').fill('Allow for a second rig');
  await page.getByRole('dialog').getByRole('button', { name: 'Reject' }).click();
  await expect(page.getByText('1 item rejected')).toBeVisible();

  await login(page, 'user');
  await page.goto('/my-work');
  await expect(page.getByText('Reason: Allow for a second rig')).toBeVisible();
  await shot(page, 'my-work');
  await page.getByRole('link', { name: '1.1 Piling' }).click();
  await page.getByRole('tab', { name: 'Approval' }).click();
  const reason = page.getByRole('alert').filter({ hasText: 'Allow for a second rig' });
  await expect(reason).toBeVisible();
  await page.getByRole('button', { name: 'Reset to Draft' }).click();
  await expect(page.getByRole('button', { name: 'Submit for Approval' })).toBeVisible();
  await expect(reason).toBeVisible(); // still there while it is being fixed
  await page.getByRole('tab', { name: 'Assignments' }).click();
  await page.getByRole('button', { name: `Duplicate assignment ${resources[1].resource_code}` }).click();
  await expect(page.getByText('Assignment duplicated')).toBeVisible();
  await api(page, 'post', `${url}/wbs/${piling?.wbs_id}/approval`, { action: 'submit' });

  await login(page, 'manager');
  await page.goto('/my-work');
  await page.getByLabel('Select 1.1 Piling').check();
  await page.getByRole('button', { name: 'Approve 1' }).click();
  await expect(page.getByText('1 item approved')).toBeVisible();

  // Approval saved a snapshot; compare the first pass with today
  await page.goto(`${url}?tab=changes`);
  await page.getByRole('combobox', { name: 'From' }).click();
  await expect(page.getByRole('option')).toHaveCount(2);
  await page.getByRole('option', { name: /First pass/ }).click();
  await expect(page.getByText('+$1,000', { exact: true })).toBeVisible();
  await shot(page, 'changes');
});
