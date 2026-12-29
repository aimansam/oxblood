import { expect, test } from '@playwright/test';
import { adminToken, createDrill, firstScenarioId, signIn, signInAsAdmin, uniqueName } from './support';

test('every operator page renders', async ({ page }) => {
  await signInAsAdmin(page);
  for (const [link, heading] of [
    ['Exercises', 'Exercises'],
    ['Organizations', 'Organizations'],
    ['Players', 'Players'],
    ['Mission Control', 'Mission Control'],
    ['Infrastructure', 'Infrastructure'],
    ['Scoreboard', 'Scoreboard'],
    ['Reports', 'Reports'],
    ['Settings', 'Settings'],
  ] as const) {
    await page.getByRole('link', { name: link, exact: true }).click();
    await expect(page.getByRole('heading', { name: heading, level: 1 })).toBeVisible();
  }
});

test('organizations list, search and briefing', async ({ page }) => {
  await signInAsAdmin(page);
  await page.getByRole('navigation', { name: 'Primary' }).getByRole('link', { name: 'Organizations', exact: true }).click();
  await expect(page.getByRole('listitem')).not.toHaveCount(0);
  await page.getByLabel('Find an organization').fill('zzzz-no-match');
  await expect(page.getByText('No organizations match your search')).toBeVisible();
  await page.getByLabel('Find an organization').fill('');
  await page.getByRole('listitem').first().getByRole('link').click();
  await expect(page.getByRole('heading', { name: 'Attack path' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Machines' })).toBeVisible();
});

test('settings: create and disable a user (admin only tabs)', async ({ page }) => {
  const sub = `e2e${Date.now().toString(36)}`;
  await signInAsAdmin(page);
  await page.goto('/app/settings?tab=users');
  await page.getByRole('button', { name: 'Add user' }).click();
  const form = page.getByRole('dialog');
  await form.getByLabel('Username').fill(sub);
  await form.getByLabel('Password').fill('short');
  await expect(page.getByText('Use at least 10 characters.')).toBeVisible();
  await form.getByLabel('Password').fill('Tester12345!');
  await form.getByRole('button', { name: 'Create user' }).click();
  await expect(page.getByText(`User ${sub} created`)).toBeVisible();
  await page.getByLabel('Find a user').fill(sub);
  const row = page.getByRole('row', { name: new RegExp(sub) });
  await row.getByRole('button', { name: `Disable ${sub}` }).click();
  await page.getByRole('button', { name: 'Disable user' }).click();
  await expect(row.getByText('disabled')).toBeVisible();
});

test('settings: a disabled user is signed out where they are', async ({ page, browser, request }) => {
  const user = { sub: `gone${Date.now().toString(36)}`, password: 'Tester12345!' };
  const headers = { 'X-Oxblood-Token': await adminToken(request) };
  await request.post('/api/v1/auth/users', { headers, data: { ...user, role: 'leader' } });
  const theirs = await (await browser.newContext()).newPage();
  await signIn(theirs, user);
  await expect(theirs.getByRole('heading', { name: 'Overview' })).toBeVisible();

  await signInAsAdmin(page);
  await page.goto('/app/settings?tab=users');
  await page.getByLabel('Find a user').fill(user.sub);
  await page.getByRole('button', { name: `Disable ${user.sub}` }).click();
  await page.getByRole('button', { name: 'Disable user' }).click();
  await expect(page.getByText(`${user.sub} can no longer sign in`)).toBeVisible();
  await theirs.goto('/app/players');
  await expect(theirs).toHaveURL(/\/login/);
});

test('settings: change your own password', async ({ page, request }) => {
  const user = { sub: `own${Date.now().toString(36)}`, password: 'Tester12345!' };
  await request.post('/api/v1/auth/users', { headers: { 'X-Oxblood-Token': await adminToken(request) }, data: { ...user, role: 'leader' } });
  await signIn(page, user);
  await page.goto('/app/settings?tab=nothing-like-this');
  await expect(page.getByText('Your account', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Change password' }).click();
  await page.getByLabel('Current password').fill(user.password);
  await page.getByLabel('New password', { exact: true }).fill('Another12345!');
  await page.getByLabel('Repeat the new password').fill('Another12345!');
  await page.getByRole('button', { name: 'Save and continue' }).click();
  await expect(page.getByText('Password changed.')).toBeVisible();
  await expect(page).not.toHaveURL(/\/(login|change-password)/);
});

test('infrastructure and maintenance degrade gracefully without Proxmox', async ({ page }) => {
  await signInAsAdmin(page);
  await page.goto('/app/infrastructure');
  await expect(page.getByText('OxBlood is not connected to Proxmox yet')).toBeVisible();
  await expect(page.getByText('Missing', { exact: true })).toHaveCount(0);
  await page.getByRole('link', { name: 'Open the Proxmox settings' }).click();
  await expect(page.getByLabel('Token secret')).toBeVisible();
  await page.goto('/app/settings?tab=updates');
  await expect(page.getByText('This copy was built from source')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Update now' })).toHaveCount(0);
  await page.goto('/app/settings?tab=maintenance');
  await expect(page.getByRole('heading', { name: 'This server' })).toBeVisible();
  await expect(page.getByText('OxBlood is not connected to Proxmox yet.')).toBeVisible();
});

test('the live range map renders and can be inspected', async ({ page, request }) => {
  const id = await createDrill(request, uniqueName('E2E live'), await firstScenarioId(request));
  await signInAsAdmin(page);
  await page.goto(`/app/exercises?drill=${id}`);
  await page.getByRole('link', { name: 'Open live range' }).click();
  await expect(page.getByRole('group', { name: 'Range topology' })).toBeVisible();
  await expect(page.locator('.rm-node').first()).toBeVisible();
  for (const control of ['Story feed', 'Networks', 'Fit range']) {
    await page.getByRole('button', { name: control }).first().click();
  }
  await page.getByRole('link', { name: 'Back to exercises' }).click();
  await expect(page).toHaveURL(/\/app\/exercises/);
});

test.describe('theme', () => {
  test.use({ colorScheme: 'dark' });

test('the toggle switches to light and is remembered', async ({ page }) => {
  await signInAsAdmin(page);
  await expect(page.locator('html')).toHaveClass(/dark/);
  await page.getByRole('button', { name: 'Switch to light theme' }).click();
  await expect(page.locator('html')).toHaveClass(/light/);
  await page.reload();
  await expect(page.locator('html')).toHaveClass(/light/);
  await page.getByRole('button', { name: 'Switch to dark theme' }).click();
  await expect(page.locator('html')).toHaveClass(/dark/);
});
});

test('with no saved choice the app follows the system theme', async ({ page }) => {
  await page.emulateMedia({ colorScheme: 'light' });
  await signInAsAdmin(page);
  await expect(page.locator('html')).toHaveClass(/light/);
});

test('an exercise that never started is not listed under Reports', async ({ page, request }) => {
  const title = uniqueName('Report check');
  const id = await createDrill(request, title, await firstScenarioId(request));
  // Stopping an exercise that never started cancels it.
  const headers = { 'X-Oxblood-Token': await adminToken(request) };
  expect((await request.post(`/api/v2/drills/${id}/stop`, { headers })).ok()).toBeTruthy();

  await signInAsAdmin(page);
  await page.getByRole('navigation', { name: 'Primary' }).getByRole('link', { name: 'Reports', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Reports', level: 1 })).toBeVisible();
  await expect(page.getByRole('searchbox').or(page.getByText('No finished exercises yet'))).toBeVisible();
  await expect(page.getByText(title)).toHaveCount(0);
  await page.goto(`/app/reports/${id}`);
  await expect(page.getByRole('heading', { name: title, level: 1 })).toBeVisible();
  await expect(page.getByText('This exercise was cancelled before it started')).toBeVisible();
});
