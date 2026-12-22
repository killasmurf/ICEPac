/**
 * Real-API checks for the stage 1 corrections: one range everywhere, local content and duty, revisions,
 * viewers read-only, audit reports for admins only. No mocks. Runs last (alphabetical) and changes the seed data.
 */
import { test, expect, type Page } from '@playwright/test';
import { readFileSync } from 'node:fs';
import path from 'node:path';

const SEED = JSON.parse(readFileSync(path.resolve(process.cwd(), '..', 'scripts', 'seed_smoke_data.json'), 'utf8'));
const API = process.env.SMOKE_API_URL ?? 'http://localhost:8010/api/v1';
const user = (role: string) => SEED.users.find((u: { role: string }) => u.role === role);

async function login(page: Page, who: { username: string; password: string }) {
  await page.goto('/login');
  await page.getByLabel('Username').fill(who.username);
  await page.getByLabel('Password', { exact: true }).fill(who.password);
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page.getByRole('heading', { name: 'Dashboard', level: 1 })).toBeVisible();
}
async function headers(page: Page) {
  return { Authorization: `Bearer ${await page.evaluate(() => localStorage.getItem('access_token'))}` };
}
async function harbourId(page: Page): Promise<number> {
  const body = await (await page.request.get(`${API}/projects?search=Harbour`, { headers: await headers(page) })).json();
  return body.items[0].id;
}
const shot = (page: Page, name: string) => page.screenshot({ path: `e2e-real/__screenshots__/stage1-${name}.png`, fullPage: true });

test('the report totals show the same range as the project page', async ({ page }) => {
  await login(page, user('admin'));
  const id = await harbourId(page);
  const est = await (await page.request.get(`${API}/projects/${id}/estimation`, { headers: await headers(page) })).json();
  const money = (v: number) => new Intl.NumberFormat('en-AU', { style: 'currency', currency: 'AUD' }).format(v);
  await page.goto(`/reports?report=cost_by_supplier&project=${id}`);
  await page.getByRole('button', { name: 'Generate' }).click();
  const totals = page.getByLabel('Report totals');
  await expect(totals).toContainText(money(est.confidence_80_low));
  await expect(totals).toContainText(money(est.confidence_80_high));
});

test('local content, target and duty flow from the form to the project, the setting and the report', async ({ page }) => {
  await login(page, user('admin'));
  const id = await harbourId(page);
  const h = await headers(page);
  const wbs = (await (await page.request.get(`${API}/projects/${id}/wbs`, { headers: h })).json()).items;
  const item = wbs.find((w: { wbs_title: string }) => w.wbs_title === 'Utilities Relocation Design');
  if (item.approval_status === 'approved') {
    await page.request.post(`${API}/projects/${id}/wbs/${item.id}/approval`, { headers: h, data: { action: 'revise' } });
  }
  await page.goto(`/projects/${id}?wbs=${item.id}`);
  await page.getByRole('button', { name: /^Edit assignment/ }).first().click();
  const dialog = page.getByRole('dialog', { name: 'Edit Assignment' });
  await expect(dialog.getByLabel('Australian content (AII) %')).toHaveValue('');
  await dialog.getByLabel('Australian content (AII) %').fill('20');
  await dialog.getByLabel('Import Content %').fill('80');
  await dialog.getByLabel('Duty %').fill('5');
  await shot(page, 'assignment-form');
  await dialog.getByRole('button', { name: 'Update' }).click();
  await expect(page.getByText('Assignment updated')).toBeVisible();

  const strip = page.getByRole('region', { name: 'Local content' });
  await expect(strip).toContainText('Recorded, not in totals');
  await expect(strip).toContainText('Provisional');
  const before = await (await page.request.get(`${API}/projects/${id}/estimation`, { headers: h })).json();
  expect(before.total_duty).toBeGreaterThan(0);

  await page.getByRole('button', { name: 'Edit details' }).click();
  await page.getByLabel('Local content target %').fill('60');
  await page.getByRole('switch', { name: 'Add duty to item totals' }).click();
  await shot(page, 'edit-project');
  await page.getByRole('button', { name: 'Save' }).click();
  await expect(strip).toContainText('Included in totals');
  await expect(strip).toContainText('short of 60% target');
  const after = await (await page.request.get(`${API}/projects/${id}/estimation`, { headers: h })).json();
  expect(after.total_pert_estimate).toBeCloseTo(before.total_pert_estimate + before.total_duty, 6);
  await shot(page, 'project-local-content');

  await page.goto(`/reports?report=local_content&project=${id}`);
  await page.getByRole('button', { name: 'Generate' }).click();
  await expect(page.getByRole('heading', { name: 'Local Content', level: 3 })).toBeVisible();
  await expect(page.getByLabel('Report totals')).toContainText(`${after.aii_pct.toFixed(1)}%`);
  await shot(page, 'local-content-report');
});

test('an approved item can be revised and its approved copy is kept', async ({ page }) => {
  await login(page, user('admin'));
  const id = await harbourId(page);
  const wbs = (await (await page.request.get(`${API}/projects/${id}/wbs`, { headers: await headers(page) })).json()).items;
  const item = wbs.find((w: { wbs_title: string }) => w.wbs_title === 'Geotechnical Survey');
  expect(item.approval_status).toBe('approved');
  await page.goto(`/projects/${id}?wbs=${item.id}`);
  await page.getByRole('tab', { name: 'Approval' }).click();
  await page.getByRole('button', { name: 'Start new revision' }).click();
  await page.getByRole('button', { name: 'Start revision' }).click();
  await expect(page.getByText('New revision started')).toBeVisible();
  await expect(page.getByRole('region', { name: 'Approved revisions' })).toContainText('Rev 1');
  await page.getByRole('button', { name: 'Submit for Approval' }).click();
  await page.getByRole('button', { name: 'Approve', exact: true }).click();
  await expect(page.getByText('Self-approved', { exact: true })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Approved revisions' })).toContainText('Rev 2');
  await shot(page, 'revisions');
});

test('a viewer sees estimates but no way to change them; audit reports are for admins', async ({ page }) => {
  await login(page, user('admin'));
  const id = await harbourId(page);
  const viewer = { username: 'stage1_viewer', password: 'Viewer#2026-x' };
  const made = await page.request.post(`${API}/admin/users`, {
    headers: await headers(page),
    data: { ...viewer, email: 'stage1_viewer@example.com', full_name: 'Vera Viewer', role: 'viewer' },
  });
  expect(made.status()).toBe(201);
  await page.goto('/reports');
  await expect(page.getByRole('radio', { name: /Change History/ })).toBeVisible();

  await page.evaluate(() => localStorage.clear());
  await login(page, viewer);
  await page.goto(`/projects/${id}`);
  await expect(page.getByRole('button', { name: 'Edit details' })).toHaveCount(0);
  await page.getByRole('treeitem', { name: /Piling/ }).click();
  await expect(page.getByRole('grid', { name: 'Resource assignments' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Add Assignment' })).toHaveCount(0);
  await page.goto(`/projects/${id}?tab=imports`);
  await expect(page.getByRole('heading', { name: 'Import history' })).toBeVisible();
  await expect(page.getByTestId('upload-dropzone')).toHaveCount(0);
  await page.goto('/reports');
  await expect(page.getByRole('radio', { name: /Cost by WBS/ })).toBeVisible();
  await expect(page.getByRole('radio', { name: /Change History/ })).toHaveCount(0);
});
