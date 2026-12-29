import { expect, test } from '@playwright/test';
import { adminToken, createPlayer, enroll, signIn, signInAsAdmin, uniqueName } from './support';

test('run an exercise from the live range: checks, start, pause, a player, stop', async ({ browser, page, request }) => {
  test.setTimeout(120_000);
  const headers = { 'X-Oxblood-Token': await adminToken(request) };
  const scenarios = (await (await request.get('/api/v1/scenarios', { headers })).json()).items as { id: number; name: string }[];
  const scenario = scenarios.find((s) => s.name === 'bank-harimau') ?? scenarios[0];
  const made = await request.post('/api/v2/drills', { headers, data: { title: uniqueName('Live range'), drill_type: 'individual', duration_limit_minutes: 60, max_participants: 10, scenario_id: scenario.id } });
  const id = (await made.json()).drill_id as number;
  const red = await createPlayer(request, 'red');
  await enroll(request, id, red.id, 'red');
  const send = async (value: string, token: string) => request.post('/api/v2/submissions', { headers: { 'X-Oxblood-Token': token }, data: { drill_id: id, lab_flag_id: 0, flag_value: value } });

  const playerCtx = await browser.newContext();
  try {
    await signInAsAdmin(page);
    await page.goto(`/app/live/${id}`);
    const state = page.getByRole('status', { name: 'Exercise state' });
    await page.getByRole('button', { name: 'Prepare range' }).click();
    await expect(state).toHaveText('Ready', { timeout: 45_000 });

    // Start says what is missing, and the checks open on top of the page.
    await expect(page.getByText('Start will be refused until:')).toBeVisible({ timeout: 15_000 });
    await page.getByRole('button', { name: 'Checks' }).click();
    const checks = page.getByRole('dialog', { name: 'Range checks' });
    await checks.getByRole('button', { name: 'Check again' }).click();
    await checks.getByRole('button', { name: 'Close' }).click();
    const blue = await createPlayer(request, 'blue');
    await enroll(request, id, blue.id, 'blue');
    await page.getByRole('button', { name: 'Start exercise' }).click();
    await expect(state).toHaveText('Live', { timeout: 15_000 });

    const player = await playerCtx.newPage();
    await signIn(player, red);
    await player.getByRole('link', { name: 'Open the map' }).click();
    await player.getByLabel('Flag', { exact: true }).fill('FLAG{bank_web_user}');
    await player.getByRole('button', { name: 'Submit', exact: true }).click();
    await expect(player.getByText('1 of 6 done')).toBeVisible();

    // A pause stops the clock and the flags.
    await page.getByRole('button', { name: 'Pause' }).click();
    await expect(state).toHaveText('Paused');
    const left = page.locator('dl > div', { hasText: 'time left' }).locator('dd');
    await expect(player.getByText('The exercise is paused.')).toBeVisible({ timeout: 15_000 });
    const before = await left.innerText();
    await page.waitForTimeout(2_500);
    expect(await left.innerText()).toBe(before);
    const token = await player.evaluate(() => localStorage.getItem('oxblood_token') ?? '');
    expect((await send('FLAG{bank_web_root}', token)).status()).toBe(409);
    await page.getByRole('button', { name: 'Resume' }).click();
    await expect(state).toHaveText('Live');

    // Stop asks first; the player is told, with a way back.
    await page.getByRole('button', { name: 'Stop', exact: true }).click();
    const confirm = page.getByRole('dialog', { name: 'Stop this exercise?' });
    await confirm.getByRole('button', { name: 'Keep it running' }).click();
    await expect(state).toHaveText('Live');
    await page.getByRole('button', { name: 'Stop', exact: true }).click();
    await confirm.getByRole('button', { name: 'Stop exercise' }).click();
    await expect(state).toHaveText('Completed', { timeout: 45_000 });
    await expect(player.getByText('This exercise has ended')).toBeVisible({ timeout: 20_000 });
    await player.getByRole('link', { name: 'Back to my mission' }).click();
    await expect(player).toHaveURL(/\/app\/mission$/);
    // The result stays on the mission page.
    const result = player.getByRole('region', { name: 'Mission' });
    await expect(result.getByText('Finished', { exact: true })).toBeVisible();
    await expect(result.getByText('1 of 6')).toBeVisible();
  } finally {
    await request.post(`/api/v2/drills/${id}/stop`, { headers });
    await playerCtx.close();
  }
});
