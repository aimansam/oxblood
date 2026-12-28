import { type Page, expect, test } from '@playwright/test';
import { ADMIN, adminToken, createDrill, createPlayer, enroll, firstScenarioId, signIn, signInAsAdmin, uniqueName } from './support';

test('create an exercise from an organization through the wizard', async ({ page }) => {
  const title = uniqueName('E2E wizard');
  await signInAsAdmin(page);
  await page.getByRole('navigation', { name: 'Primary' }).getByRole('link', { name: 'Organizations', exact: true }).click();
  await page.getByRole('listitem').first().getByRole('link').click();
  await page.getByRole('button', { name: 'Create exercise' }).click();

  const dialog = page.getByRole('dialog');
  await expect(dialog.getByText('New exercise')).toBeVisible();
  await dialog.getByLabel('Title').fill(title);
  await dialog.getByRole('button', { name: 'Next' }).click();
  await dialog.getByRole('button', { name: 'Next' }).click(); // Format: free play is the default

  // No Proxmox in the test stack: one clear banner, details collapsed.
  await expect(dialog.getByText('Proxmox is not connected.')).toBeVisible();
  await dialog.getByRole('button', { name: 'Create scheduled' }).click();
  await page.getByRole('button', { name: 'Create', exact: true }).last().click();

  await expect(page).toHaveURL(/\/app\/exercises\?drill=\d+/);
  await expect(page.getByRole('heading', { name: title })).toBeVisible();
});

test('the wizard rejects more than 20 participants', async ({ page }) => {
  await signInAsAdmin(page);
  await page.getByRole('button', { name: 'New exercise' }).first().click();
  const dialog = page.getByRole('dialog');
  await dialog.getByRole('option').first().click();
  await dialog.getByRole('button', { name: 'Next' }).click();
  await dialog.getByLabel('Max participants').fill('50');
  await expect(dialog.getByText('Enter 1 to 20 participants')).toBeVisible();
  await dialog.getByRole('button', { name: 'Next' }).click();
  await expect(dialog.getByRole('listitem', { name: 'Setup' })).toHaveCount(0); // stayed on Details
  await expect(dialog.getByLabel('Max participants')).toBeVisible();
});

test('edit, duplicate and delete an exercise', async ({ page, request }) => {
  const title = uniqueName('E2E actions');
  const id = await createDrill(request, title, await firstScenarioId(request));
  const headers = { 'X-Oxblood-Token': await adminToken(request) };
  await request.put(`/api/v2/drills/${id}/format`, { headers, data: { mode: 'team', teams: 4, rounds: 2 } });
  await signInAsAdmin(page);
  await page.goto(`/app/exercises?drill=${id}`);
  const card = page.getByLabel(`Exercise ${title}`, { exact: true });
  await expect(card.getByText('Team competition')).toBeVisible();

  await page.getByRole('button', { name: 'Edit', exact: true }).click();
  await page.getByLabel('Max participants').fill('6');
  await page.getByLabel('Duration (minutes)').fill('');
  await page.getByLabel('Description').fill('Brief');
  await page.getByRole('button', { name: 'Save changes' }).click();
  await expect(card.getByText('6 seats')).toBeVisible();
  await expect(card.getByText('No time limit')).toBeVisible();
  await expect(card.getByText('Brief')).toBeVisible();
  // A field can be emptied again.
  await page.getByRole('button', { name: 'Edit', exact: true }).click();
  await page.getByLabel('Description').fill('');
  await page.getByRole('button', { name: 'Save changes' }).click();
  await expect(card.getByText('No mission description.')).toBeVisible();

  // The copy opens, with the teams and rounds of the original.
  await page.getByRole('button', { name: 'Duplicate' }).click();
  await expect(page.getByRole('heading', { name: `${title} (Copy)` })).toBeVisible();
  const copy = Number(new URL(page.url()).searchParams.get('drill'));
  expect(copy).not.toBe(id);
  expect((await (await request.get(`/api/v2/drills/${copy}/teams`, { headers })).json()).teams).toHaveLength(4);
  expect((await (await request.get(`/api/v2/drills/${copy}/rounds`, { headers })).json()).rounds).toHaveLength(2);

  await page.getByRole('button', { name: 'Delete', exact: true }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click();
  await expect(page.getByText('Exercise deleted')).toBeVisible();
  // An old link to it says so.
  await page.goto(`/app/exercises?drill=${copy}`);
  await expect(page.getByText(`Exercise #${copy} does not exist. It may have been deleted.`)).toBeVisible();
});

test('Edit always starts from the exercise that is open', async ({ page, request }) => {
  const [first, second] = [uniqueName('E2E first'), uniqueName('E2E second')];
  await createDrill(request, first);
  await createDrill(request, second);
  await signInAsAdmin(page);
  await page.goto('/app/exercises');
  await page.getByRole('button', { name: new RegExp(first) }).click();
  await page.getByRole('button', { name: 'Edit', exact: true }).click();
  await page.getByLabel('Title').fill('Abandoned');
  await page.getByRole('button', { name: 'Cancel', exact: true }).click();
  await page.getByRole('button', { name: 'Edit', exact: true }).click();
  await expect(page.getByLabel('Title')).toHaveValue(first);
  await page.keyboard.press('Escape');
  await page.getByRole('button', { name: new RegExp(second) }).click();
  await page.getByRole('button', { name: 'Edit', exact: true }).click();
  await expect(page.getByLabel('Title')).toHaveValue(second);
});

test('fewer seats than enrolled players is refused with the reason', async ({ page, request }) => {
  const id = await createDrill(request, uniqueName('E2E seats'));
  for (const side of ['red', 'blue'] as const) await enroll(request, id, (await createPlayer(request, side)).id, side);
  await signInAsAdmin(page);
  await page.goto(`/app/exercises?drill=${id}`);
  await page.getByRole('button', { name: 'Edit', exact: true }).click();
  await page.getByLabel('Max participants').fill('1');
  await page.getByRole('button', { name: 'Save changes' }).click();
  await expect(page.getByText('2 players are already enrolled, so it needs at least 2 seats.', { exact: true })).toBeVisible();
});

test('operators run exercises but are not offered what only admins may do', async ({ page, request }) => {
  const id = await createDrill(request, uniqueName('E2E operator'), await firstScenarioId(request));
  const user = { sub: `operator${Date.now().toString(36)}`, password: 'Player12345!' };
  await request.post('/api/v1/auth/users', { headers: { 'X-Oxblood-Token': await adminToken(request) }, data: { ...user, role: 'leader' } });
  await signIn(page, user);
  await expect(page.getByRole('heading', { name: 'Overview' })).toBeVisible();
  await page.goto(`/app/exercises?drill=${id}`);
  await expect(page.getByRole('button', { name: 'Prepare range' })).toBeVisible();
  for (const name of ['New exercise', 'Edit', 'Duplicate', 'Delete']) await expect(page.getByRole('button', { name, exact: true })).toHaveCount(0);
});

/** Show one real exercise in a state the mock Proxmox cannot reach. */
async function inState(page: Page, id: number, status: string, environment_config: Record<string, unknown>) {
  await page.route(/\/api\/v2\/drills\?/, async (route) => {
    const body = await (await route.fetch()).json();
    for (const d of body.drills) if (d.id === id) Object.assign(d, { status, environment_config });
    await route.fulfill({ json: body });
  });
}

test('a failed cleanup is shown and can be run again', async ({ page, request }) => {
  const id = await createDrill(request, uniqueName('E2E stuck'));
  await signInAsAdmin(page);
  await inState(page, id, 'completed', { provision_status: 'started', provision_run_id: 1, cleanup_status: 'failed', cleanup_error: 'storage is busy' });
  const answers = ['failed', 'stopped'];
  await page.route(`**/api/v2/drills/${id}/stop`, (route) => route.fulfill({ json: { cleanup_status: answers.shift() } }));
  await page.goto(`/app/exercises?drill=${id}`);
  await expect(page.getByText(/no other exercise can use the range\. storage is busy/)).toBeVisible();
  await expect(page.getByRole('button', { name: 'Delete', exact: true })).toHaveCount(0);
  await page.getByRole('button', { name: 'Clean up again' }).click();
  await expect(page.getByText('Its machines could not be removed. Check Proxmox, then clean up again.')).toBeVisible();
  await page.getByRole('button', { name: 'Clean up again' }).click();
  await expect(page.getByText('Machines removed')).toBeVisible();
});

test('failed range checks list what is wrong and offer Start, not another build', async ({ page, request }) => {
  const id = await createDrill(request, uniqueName('E2E checks'), await firstScenarioId(request));
  await signInAsAdmin(page);
  await inState(page, id, 'scheduled', { provision_status: 'validation_failed', provision_run_id: 1 });
  let state = 'needs_attention';
  await page.route('**/range-health', (route) => route.fulfill({ json: { checks: [{ id: 'web', label: 'Bank website', state, detail: 'Port 443 did not answer.', required: true }] } }));
  let started = false;
  await page.route(`**/api/v2/drills/${id}/start`, (route) => ((started = true), route.fulfill({ json: {} })));
  await page.goto(`/app/exercises?drill=${id}`);
  await expect(page.getByText('Checks failed', { exact: true }).first()).toBeVisible();
  await expect(page.getByText('Port 443 did not answer.')).toBeVisible();
  await expect(page.getByRole('button', { name: /preparation|Prepare/ })).toHaveCount(0);
  state = 'ready';
  await page.getByRole('button', { name: 'Start', exact: true }).click();
  await expect(page.getByText('Exercise started')).toBeVisible();
  expect(started).toBe(true);
});

test('cancelling before the start says it is final, and a busy range names the exercise using it', async ({ page, request }) => {
  test.setTimeout(90_000);
  const headers = { 'X-Oxblood-Token': await adminToken(request) };
  const scenario = await firstScenarioId(request);
  const [holder, waiting] = [uniqueName('E2E holder'), uniqueName('E2E waiting')];
  const id = await createDrill(request, holder, scenario);
  const other = await createDrill(request, waiting, scenario);
  try {
    expect((await request.post(`/api/v2/drills/${id}/prepare`, { headers })).ok()).toBeTruthy();
    await signInAsAdmin(page);
    await page.goto(`/app/exercises?drill=${other}`);
    await page.getByRole('button', { name: 'Prepare range' }).click();
    await expect(page.getByText(`“${holder}” is using the range. Stop it first.`)).toBeVisible();
    await page.getByRole('button', { name: 'View it' }).click();
    await expect(page.getByRole('heading', { name: holder })).toBeVisible();

    await page.getByRole('button', { name: 'Cancel exercise' }).click();
    const dialog = page.getByRole('dialog', { name: 'Cancel this exercise for good?' });
    await expect(dialog.getByText(/cannot be started later/)).toBeVisible();
    await dialog.getByRole('button', { name: 'Keep it' }).click();
    await expect(dialog).toHaveCount(0);
    await page.getByRole('button', { name: 'Cancel exercise' }).click();
    await dialog.getByRole('button', { name: 'Cancel exercise' }).click();
    await expect(page.getByText('Cancelled', { exact: true }).first()).toBeVisible({ timeout: 45_000 });
    await expect(page.getByRole('tab', { name: 'archive' })).toHaveAttribute('aria-selected', 'true');
  } finally {
    await request.post(`/api/v2/drills/${id}/stop`, { headers });
  }
});

test('the live exercise is listed first, even behind 200 newer ones', async ({ page, request }) => {
  const id = await createDrill(request, uniqueName('E2E oldest'));
  await signIn(page, ADMIN);
  await expect(page.getByRole('heading', { name: 'Overview' })).toBeVisible();
  const mine = { ...(await (await request.get(`/api/v2/drills/${id}`, { headers: { 'X-Oxblood-Token': await adminToken(request) } })).json()), status: 'active', created_at: '2020-01-01T00:00:00' };
  const newer = Array.from({ length: 200 }, (_, n) => ({ ...mine, id: 100_000 + n, title: `Newer ${n}`, status: 'scheduled', created_at: '2026-01-01T00:00:00' }));
  await page.route(/\/api\/v2\/drills\?/, (route) => route.fulfill({ json: { drills: new URL(route.request().url()).searchParams.get('skip') === '0' ? newer : [mine] } }));
  await page.goto('/app/exercises');
  const first = page.getByRole('main').getByRole('listitem').first();
  await expect(first).toContainText(mine.title);
  await first.getByRole('link', { name: 'Open live range' }).click();
  await expect(page).toHaveURL(new RegExp(`/app/live/${id}$`));
});

test('a scheduled exercise with a scenario can be prepared; one without cannot', async ({ page, request }) => {
  const withScenario = await createDrill(request, uniqueName('E2E prep'), await firstScenarioId(request));
  const without = await createDrill(request, uniqueName('E2E noscenario'));
  await signInAsAdmin(page);
  await page.goto(`/app/exercises?drill=${withScenario}`);
  await expect(page.getByRole('button', { name: 'Prepare range' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Start', exact: true })).toHaveCount(0);
  await page.goto(`/app/exercises?drill=${without}`);
  await expect(page.getByRole('button', { name: 'Prepare range' })).toHaveCount(0);
});
