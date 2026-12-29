import { expect, test } from '@playwright/test';
import { RED, adminToken, createDrill, firstScenarioId, signIn, uniqueName } from './support';

test('a player sees only their mission screen and cannot reach operator pages', async ({ page }) => {
  await signIn(page, RED);
  await expect(page).toHaveURL(/\/app\/mission$/);
  await expect(page.getByRole('navigation', { name: 'Primary' })).toHaveCount(0);
  for (const path of ['/app/settings', '/app/infrastructure', '/app/players']) {
    await page.goto(path);
    await expect(page).toHaveURL(/\/app\/mission$/);
  }
});

test('an enrolled player sees the waiting state for a scheduled exercise', async ({ page, request }) => {
  const token = await adminToken(request);
  const headers = { 'X-Oxblood-Token': token };
  const users = await (await request.get('/api/v1/auth/users', { headers })).json();
  const rows = Array.isArray(users) ? users : (users.items ?? users.users);
  const player = rows.find((u: { sub: string }) => u.sub === RED.sub);
  // One scheduled exercise at a time keeps the mission screen deterministic.
  const existing = await (await request.get('/api/v2/drills', { headers })).json();
  for (const d of existing.drills.filter((x: { status: string }) => x.status === 'scheduled')) {
    await request.delete(`/api/v2/drills/${d.id}`, { headers });
  }
  const id = await createDrill(request, uniqueName('E2E mission'), await firstScenarioId(request));
  const enrolled = await request.post(`/api/v2/drills/${id}/participants`, { headers, data: { user_id: player.id, role: 'red' } });
  expect(enrolled.ok()).toBeTruthy();

  await signIn(page, RED);
  const mission = page.getByRole('region', { name: 'Mission' });
  await expect(mission.getByText('Scheduled', { exact: true })).toBeVisible();
  await expect(mission.getByText('Your side')).toBeVisible();
  // The steps and the VPN file are for a running exercise.
  await expect(page.getByRole('heading', { name: 'Attack guide' })).toHaveCount(0);
  await expect(page.getByRole('button', { name: /VPN file/ })).toHaveCount(0);

  await page.getByRole('link', { name: 'Change password' }).click();
  await expect(page.getByRole('heading', { name: 'Choose your password' })).toBeVisible();
  await page.getByRole('button', { name: 'Cancel' }).click();
  await expect(page).toHaveURL(/\/app\/mission$/);
});
