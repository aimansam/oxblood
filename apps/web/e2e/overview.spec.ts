import { expect, test } from '@playwright/test';
import { adminToken, createDrill, createPlayer, enroll, signIn, signInAsAdmin, uniqueName } from './support';

test('Overview follows an exercise from its players to its end, by name and by whom', async ({ page, request }) => {
  const headers = { 'X-Oxblood-Token': await adminToken(request) };
  const title = uniqueName('Overview');
  const id = await createDrill(request, title);
  for (const side of ['red', 'blue'] as const) await enroll(request, id, (await createPlayer(request, side)).id, side);
  await signInAsAdmin(page);
  // The shared test database holds other tests' exercises: show only this one.
  await page.route(/\/api\/v2\/drills\?/, async (route) => {
    const body = await (await route.fetch()).json();
    await route.fulfill({ json: { drills: body.drills.filter((d: { id: number }) => d.id === id) } });
  });
  const activity = page.getByLabel('Recent activity');
  const line = (text: string) => activity.getByRole('link').filter({ hasText: title }).filter({ hasText: text });

  try {
    expect((await request.post(`/api/v2/drills/${id}/start`, { headers })).ok()).toBeTruthy();
    await page.goto('/app/');
    await expect(page.getByRole('heading', { name: 'Live exercise' })).toBeVisible();
    await expect(page.getByRole('link', { name: 'Open live range' })).toHaveAttribute('href', `/app/live/${id}`);
    await expect(line('Exercise started')).toContainText('by admin');
    await expect(line('2 players added')).toBeVisible();

    await request.post(`/api/v2/drills/${id}/pause`, { headers });
    await page.reload();
    await expect(page.getByRole('heading', { name: 'Paused exercise' })).toBeVisible();
    await expect(page.getByRole('link', { name: /^Live/ })).toContainText('1 paused');
  } finally {
    await request.post(`/api/v2/drills/${id}/stop`, { headers });
  }
  await page.reload();
  await expect(page.getByText('Nothing scheduled')).toBeVisible();
  await line('Exercise finished').click();
  await expect(page).toHaveURL(new RegExp(`/app/exercises\\?drill=${id}$`));
  await expect(page.getByLabel(`Exercise ${title}`)).toBeVisible();

  await page.goto('/app/');
  await page.getByRole('link', { name: /^Completed/ }).click();
  await expect(page.getByRole('tab', { name: 'archive' })).toHaveAttribute('aria-selected', 'true');
});

test('Overview offers operators nothing the server would refuse', async ({ page, request }) => {
  const user = { sub: `ov${Date.now().toString(36)}`, password: 'Player12345!' };
  await request.post('/api/v1/auth/users', { headers: { 'X-Oxblood-Token': await adminToken(request) }, data: { ...user, role: 'leader' } });
  const refused: string[] = [];
  page.on('response', (r) => r.status() === 403 && refused.push(r.url()));
  await page.route(/\/api\/v2\/drills\?/, (route) => route.fulfill({ json: { drills: [] } }));
  await signIn(page, user);
  await expect(page.getByText('An admin has to create an exercise first.')).toBeVisible();
  await expect(page.getByRole('button', { name: 'New exercise' })).toHaveCount(0);
  expect(refused).toEqual([]);
});

test('Overview says when the server fails, and recovers', async ({ page }) => {
  await signInAsAdmin(page);
  await page.route(/\/api\/v2\/drills\?/, (route) => route.fulfill({ status: 503, body: '' }));
  await page.reload();
  await expect(page.getByRole('alert')).toContainText('The exercises could not be loaded.', { timeout: 20_000 });
  await expect(page.getByText('Nothing scheduled')).toHaveCount(0);
  await page.unroute(/\/api\/v2\/drills\?/);
  await page.getByRole('button', { name: 'Retry' }).click();
  await expect(page.getByRole('alert')).toHaveCount(0);
  await expect(page.getByRole('heading', { name: 'Recent exercises' })).toBeVisible();
});
