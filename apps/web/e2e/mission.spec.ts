import { type Page, expect, test } from '@playwright/test';
import { adminToken, createDrill, createPlayer, enroll, firstScenarioId, signIn, signInAsAdmin, uniqueName } from './support';

const card = (page: Page) => page.getByLabel('Next step');
const listOnly = (page: Page, drills: unknown[]) => page.route(/\/api\/v2\/drills\?/, (route) => route.fulfill({ json: { drills } }));
const made = (id: number, extra: Record<string, unknown> = {}) => ({ id, title: `Exercise ${id}`, drill_type: 'individual', status: 'scheduled', scenario_id: 1, created_at: `2026-12-0${id}T08:00:00`, duration_limit_minutes: 60, environment_config: {}, ...extra });
const built = { provision_status: 'started', provision_run_id: 1 };

test('Mission Control walks an exercise from players to the live range', async ({ page, request }) => {
  test.setTimeout(90_000);
  const headers = { 'X-Oxblood-Token': await adminToken(request) };
  const title = uniqueName('Mission');
  const id = await createDrill(request, title, await firstScenarioId(request));
  await signInAsAdmin(page);
  // The shared test database holds other tests' exercises: show only this one.
  await page.route(/\/api\/v2\/drills\?/, async (route) => {
    const body = await (await route.fetch()).json();
    await route.fulfill({ json: { drills: body.drills.filter((d: { id: number }) => d.id === id) } });
  });
  try {
    await page.goto('/app/mission-control');
    await expect(card(page).getByRole('heading', { name: title })).toBeVisible();
    await expect(card(page).getByRole('link', { name: 'Add players' })).toHaveAttribute('href', `/app/players?drill=${id}`);
    await expect(page.getByText('Not set up')).toBeVisible();

    for (const side of ['red', 'blue'] as const) await enroll(request, id, (await createPlayer(request, side)).id, side);
    await page.reload();
    await card(page).getByRole('button', { name: 'Prepare range' }).click();
    const start = card(page).getByRole('button', { name: 'Start exercise' });
    await expect(start).toBeVisible({ timeout: 45_000 });
    await expect(card(page).getByText('Ready', { exact: true })).toBeVisible();
    await expect(page.getByText('All checks passed', { exact: true })).toBeVisible();

    // Starting asks first: it lets players in and starts the clock.
    await start.click();
    const dialog = page.getByRole('dialog', { name: 'Start this exercise?' });
    await expect(dialog.getByText(/60 minutes/)).toBeVisible();
    await dialog.getByRole('button', { name: 'Not yet' }).click();
    await expect(start).toBeVisible();
    await start.click();
    await dialog.getByRole('button', { name: 'Start exercise' }).click();
    await expect(page).toHaveURL(new RegExp(`/app/live/${id}$`));
    await page.goto('/app/mission-control');
    await expect(card(page).getByRole('link', { name: 'Open live range' })).toHaveAttribute('href', `/app/live/${id}`);
  } finally {
    await request.post(`/api/v2/drills/${id}/stop`, { headers });
  }
});

test('Mission Control puts what blocks the range first and names failing checks', async ({ page }) => {
  await signInAsAdmin(page);
  const checks = [
    { id: 'mission-roster', label: 'Required teams are enrolled', state: 'ready', required: true },
    { id: 'web', label: 'Bank website answers', state: 'needs_attention', detail: 'Port 443 did not answer.', required: true },
  ];
  await page.route('**/range-health', (route) => route.fulfill({ json: { checks } }));
  await listOnly(page, [made(3), made(2, { environment_config: { ...built, provision_status: 'validation_failed' } })]);
  await page.goto('/app/mission-control');
  await expect(card(page).getByRole('heading', { name: 'Exercise 2' })).toBeVisible();
  await expect(page.getByText('Bank website answers')).toBeVisible();
  await expect(page.getByText('Port 443 did not answer.')).toBeVisible();
  await expect(page.getByText('1 of 2', { exact: true })).toBeVisible();

  await listOnly(page, [made(3), made(1, { status: 'completed', environment_config: { ...built, cleanup_status: 'failed', cleanup_error: 'storage is busy' } })]);
  await page.reload();
  await expect(card(page).getByText(/storage is busy/)).toBeVisible();
  await expect(card(page).getByRole('link', { name: 'Go to cleanup' })).toHaveAttribute('href', '/app/exercises?drill=1');
});

test('Mission Control does not guess: slow checks give no advice, a failed list says so', async ({ page }) => {
  await signInAsAdmin(page);
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route('**/range-health', async (route) => {
    await held;
    await route.fulfill({ json: { checks: [{ id: 'web', label: 'Web', state: 'ready', required: true }] } });
  });
  await listOnly(page, [made(2, { environment_config: built })]);
  await page.goto('/app/mission-control');
  await expect(card(page).getByRole('heading', { name: 'Exercise 2' })).toBeVisible();
  await expect(card(page).getByRole('link')).toHaveCount(0);
  await expect(card(page).getByRole('button')).toHaveCount(0);
  release();
  await expect(card(page).getByRole('button', { name: 'Start exercise' })).toBeVisible();

  await page.route(/\/api\/v2\/drills\?/, (route) => route.fulfill({ status: 500, json: { detail: 'boom' } }));
  await page.reload();
  await expect(page.getByRole('alert')).toContainText('boom', { timeout: 20_000 });
  await expect(card(page)).toHaveCount(0);
});

test('operators see whether Proxmox is there, and nothing only admins can do', async ({ page, request }) => {
  const user = { sub: `op${Date.now().toString(36)}`, password: 'Player12345!' };
  await request.post('/api/v1/auth/users', { headers: { 'X-Oxblood-Token': await adminToken(request) }, data: { ...user, role: 'leader' } });
  const refused: string[] = [];
  page.on('response', (r) => r.status() === 403 && refused.push(r.url()));
  await signIn(page, user);
  await expect(page.getByRole('heading', { name: 'Overview' })).toBeVisible();
  await listOnly(page, []);
  await page.goto('/app/mission-control');
  await expect(page.getByText('Not set up')).toBeVisible();
  await expect(page.getByText('An admin has to create an exercise first.')).toBeVisible();
  await expect(page.getByRole('button', { name: 'New exercise' })).toHaveCount(0);
  expect(refused).toEqual([]);
});
