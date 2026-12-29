import { type APIRequestContext, expect, test } from '@playwright/test';
import { adminToken, createDrill, createPlayer, enroll, playerToken, signIn, signInAsAdmin, stopDrill, uniqueName } from './support';

const RED_FLAG = 'FLAG{e2e_red}';

/** An exercise with one red flag and no range: with a range, every round plants new values the API never tells. */
async function flagDrill(request: APIRequestContext, title: string): Promise<number> {
  const headers = { 'X-Oxblood-Token': await adminToken(request) };
  const id = await createDrill(request, title);
  expect((await request.post(`/api/v2/drills/${id}/flags`, { headers, data: { name: 'red-web', value: RED_FLAG, points: 100 } })).ok()).toBeTruthy();
  return id;
}

/** Flags score only while the exercise is live. */
async function start(request: APIRequestContext, drill: number) {
  live = drill;
  expect((await request.post(`/api/v2/drills/${drill}/start`, { headers: { 'X-Oxblood-Token': await adminToken(request) } })).ok()).toBeTruthy();
}

let live = 0; // the exercise a test started
test.afterEach(async ({ request }) => {
  if (live) await stopDrill(request, live);
  live = 0;
});

test('a referee runs a two-team round and the scoreboard follows', async ({ page, request }) => {
  const drill = await flagDrill(request, uniqueName('E2E competition'));
  const reds = await createPlayer(request, 'red');
  const blues = await createPlayer(request, 'blue');
  await enroll(request, drill, reds.id, 'red');
  await enroll(request, drill, blues.id, 'blue');

  // --- referee: teams, rounds
  await signInAsAdmin(page);
  await page.goto(`/app/players?drill=${drill}`);
  await page.getByLabel('Number of teams').selectOption('2');
  await page.getByRole('button', { name: 'Create teams' }).click();
  await expect(page.getByText('Teams created')).toBeVisible();

  await page.getByLabel('Add a player to Alpha').selectOption({ label: `${reds.sub}` });
  await page.getByRole('button', { name: 'Add', exact: true }).first().click();
  await expect(page.getByText('1 of 2 enrolled players are in a team.')).toBeVisible(); // refresh finished
  await page.getByLabel('Add a player to Bravo').selectOption({ label: `${blues.sub}` });
  await page.getByRole('button', { name: 'Add', exact: true }).nth(1).click();
  await expect(page.getByText('2 of 2 enrolled players are in a team.')).toBeVisible();

  // A position for each side; the captain is the incident lead without being asked.
  await page.getByRole('button', { name: 'Fill in positions' }).click();
  await expect(page.getByText('2 players got a position')).toBeVisible();
  await expect(page.getByLabel(`Red position of ${reds.sub}`)).toHaveValue('external_tester,internal_tester');
  await page.getByLabel(`Red position of ${reds.sub}`).selectOption({ label: 'Internal tester' });
  await expect(page.getByText(`Position of ${reds.sub} saved`)).toBeVisible();

  await start(request, drill);
  await page.getByRole('link', { name: 'Competition', exact: true }).click(); // the teams came with two rounds
  await page.getByRole('tab', { name: 'Rounds' }).click();
  await expect(page.getByText('Round 2')).toBeVisible();
  await page.getByRole('button', { name: 'Start round' }).click();
  await expect(page.getByText('Round 1 started')).toBeVisible();

  // --- player: scores once, not twice
  const token = await playerToken(request, reds);
  const submit = async () =>
    (await request.post('/api/v2/submissions?user_id=0', { headers: { 'X-Oxblood-Token': token }, data: { drill_id: drill, lab_flag_id: 0, flag_value: RED_FLAG, hints_used: 0 } })).json();
  const first = await submit();
  expect(first.is_correct).toBe(true);
  expect(first.first_blood).toBe(true);
  const again = await submit();
  expect(again.already_captured).toBe(true);
  expect(again.points_earned).toBe(0);

  // --- referee: penalty needs a reason, then shows in the ledger and the totals
  await page.getByRole('tab', { name: 'Scoreboard and referee' }).click();
  await expect(page.getByText('Top players')).toBeVisible(); // the scoreboard has loaded
  await expect(page.getByText(`1. ${reds.sub}`)).toBeHidden(); // players are listed there, collapsed
  await expect(page.getByText(`Flag · ${reds.sub}`)).toBeVisible(); // the ledger says who captured it
  await page.getByLabel('Team', { exact: true }).selectOption({ label: 'Alpha' });
  await page.getByLabel('Type', { exact: true }).selectOption('penalty');
  await page.getByLabel('Points', { exact: true }).fill('20');
  await expect(page.getByRole('button', { name: 'Record' })).toBeDisabled(); // no reason yet
  await page.getByLabel('Reason').fill('broke the shared DNS');
  await page.getByRole('button', { name: 'Record' }).click();
  await expect(page.getByText('Penalty recorded')).toBeVisible();
  await expect(page.getByText('broke the shared DNS')).toBeVisible();
  const total = page.getByRole('row', { name: /Alpha/ }).locator('td').last();
  await expect(total).toHaveText(String(first.points_earned + first.first_blood_bonus - 20));

  // --- referee: a mistake is taken back, and the ledger says so
  await page.getByRole('button', { name: 'Undo broke the shared DNS for Alpha' }).click();
  await expect(page.getByText('Score change undone')).toBeVisible();
  await expect(total).toHaveText(String(first.points_earned + first.first_blood_bonus));

  // --- freeze: late points are hidden from players, visible to the referee
  const headers = { 'X-Oxblood-Token': await adminToken(request) };
  const teamId = (await (await request.get(`/api/v2/drills/${drill}/teams`, { headers })).json()).teams[0].id;
  await page.getByRole('tab', { name: 'Rounds' }).click();
  await page.getByRole('button', { name: 'Freeze now' }).click();
  await expect(page.getByText(/Scoreboard frozen: players see the points of/)).toBeVisible();
  expect((await request.post(`/api/v2/drills/${drill}/score-events`, { headers, data: { team_id: teamId, points: 40, reason: 'late report' } })).ok()).toBeTruthy();
  const player = await (await request.get(`/api/v2/drills/${drill}/scoreboard`, { headers: { 'X-Oxblood-Token': token } })).json();
  const referee = await (await request.get(`/api/v2/drills/${drill}/scoreboard`, { headers })).json();
  expect(player.frozen).toBe(true);
  expect(referee.frozen).toBe(false);
  const alpha = (b: { teams: { name: string; total: number }[] }) => b.teams.find((t) => t.name === 'Alpha')?.total ?? 0;
  expect(alpha(player)).toBe(alpha(referee) - 40);

  // The Scoreboard page and the big screen hold back the same points, until the referee asks for them.
  const competition = page.url();
  await page.goto(`/app/scoreboard/screen?drill=${drill}`);
  await expect(page.getByRole('list', { name: 'Standings' }).getByRole('listitem').filter({ hasText: 'Alpha' })).toContainText(String(alpha(player)));
  await expect(page.getByText(/The scoreboard is frozen/)).toBeVisible();
  await page.getByRole('link', { name: 'Close the big screen' }).click();
  const row = page.getByRole('row').filter({ hasText: 'Alpha' });
  await expect(row).toContainText(String(alpha(player)));
  await page.getByRole('button', { name: 'Show live points' }).click();
  await expect(row).toContainText(String(alpha(referee)));
  await page.goto(competition);

  // --- the exercise ends during the freeze: its round ends too, and everyone sees the final points
  await stopDrill(request, drill);
  live = 0;
  const final = await (await request.get(`/api/v2/drills/${drill}/scoreboard`, { headers: { 'X-Oxblood-Token': token } })).json();
  expect(final.frozen).toBe(false);
  expect(alpha(final)).toBe(alpha(referee));
  await page.reload();
  await expect(page.getByText('This exercise is over, so its rounds can no longer be changed.')).toBeVisible();
  await expect(page.getByRole('button', { name: /Finish round|Start round|Reset range/ })).toHaveCount(0);
});

test('a player sees their team, side and the standings on the mission screen', async ({ page, request }) => {
  const drill = await flagDrill(request, uniqueName('E2E player view'));
  const red = await createPlayer(request, 'red');
  const blue = await createPlayer(request, 'blue');
  await enroll(request, drill, red.id, 'red');
  await enroll(request, drill, blue.id, 'blue');
  const headers = { 'X-Oxblood-Token': await adminToken(request) };
  const teams = (await (await request.post(`/api/v2/drills/${drill}/teams`, { headers, data: { count: 2 } })).json()).teams;
  await request.put(`/api/v2/drills/${drill}/teams/${teams[0].id}/members/${red.id}`, { headers });
  await request.put(`/api/v2/drills/${drill}/teams/${teams[1].id}/members/${blue.id}`, { headers });
  await start(request, drill);
  await request.post(`/api/v2/drills/${drill}/rounds/plan`, { headers, data: { rounds: 2 } });
  await request.post(`/api/v2/drills/${drill}/rounds/1/start`, { headers });

  await signIn(page, red);
  await expect(page.getByText('Alpha').first()).toBeVisible();
  await expect(page.getByText('Round 1: you play Red')).toBeVisible();

  // The referee fills in the positions; the player reads theirs, and finds an empty skill record.
  expect(await (await request.post(`/api/v2/drills/${drill}/positions/fill`, { headers })).json()).toEqual({ changed: 2 });
  await expect(page.getByRole('region', { name: 'Your work' })).toContainText('External tester', { timeout: 15_000 });
  await page.getByRole('link', { name: 'My skills' }).click();
  await expect(page.getByText('No skills yet')).toBeVisible();
  await page.getByRole('link', { name: 'My mission' }).click();
  await expect(page.getByRole('row', { name: /Bravo/ })).toBeVisible();

  // The other side's flags do not score for a team on the wrong side.
  const blueToken = await playerToken(request, blue);
  const wrong = await (await request.post('/api/v2/submissions?user_id=0', { headers: { 'X-Oxblood-Token': blueToken }, data: { drill_id: drill, lab_flag_id: 0, flag_value: RED_FLAG, hints_used: 0 } })).json();
  expect(wrong.is_correct).toBe(false);
  expect(wrong.message).toContain('That is a red flag; your team plays blue this round.');

  // The next round swaps the sides, and the page of the red account follows.
  await request.post(`/api/v2/drills/${drill}/rounds/1/finish`, { headers });
  await expect(page.getByText('Waiting for Round 2. Your team plays Blue.')).toBeVisible({ timeout: 15_000 });
  await request.post(`/api/v2/drills/${drill}/rounds/2/start`, { headers });
  await expect(page.getByText('Round 2: you play Blue')).toBeVisible({ timeout: 15_000 });
  await expect(page.getByRole('banner').getByText('blue', { exact: true })).toBeVisible();
});
