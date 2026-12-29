import { expect, test } from '@playwright/test';
import { adminToken, createDrill, createPlayer, enroll, firstScenarioId, signInAsAdmin, uniqueName } from './support';

test('pasted names become accounts with a credentials sheet', async ({ page, request }) => {
  const id = await createDrill(request, uniqueName('E2E names'), await firstScenarioId(request));
  await signInAsAdmin(page);
  await page.goto(`/app/players?drill=${id}`);
  await page.getByRole('tab', { name: 'Paste names' }).click();
  const stamp = Date.now().toString(36);
  await page.getByLabel('Player names').fill(`Ana ${stamp}\nBen ${stamp}\n  \nCara ${stamp}`);
  await page.getByRole('button', { name: 'Create 3 accounts' }).click();
  const sheet = page.getByRole('status', { name: 'New player accounts' });
  await expect(sheet.getByText('3 accounts created and enrolled')).toBeVisible();
  await expect(sheet.getByText(`ana.${stamp}`)).toBeVisible();
  await expect(sheet.getByRole('button', { name: 'Download CSV' })).toBeVisible();
  await expect(page.getByText('3 / 10 enrolled')).toBeVisible();

  // The passwords are shown only once, so a look at the full list must not lose them.
  await page.getByRole('tab', { name: 'All players' }).click();
  await expect(sheet).toBeHidden();
  await expect(page.getByRole('row').filter({ hasText: `ana.${stamp}` })).toBeVisible();
  await page.getByRole('tab', { name: 'By exercise' }).click();
  await expect(sheet.getByText(`ana.${stamp}`)).toBeVisible();
});

test('a whole event goes in one paste, each person to their team', async ({ page, request }) => {
  const id = await createDrill(request, uniqueName('E2E one paste'), await firstScenarioId(request));
  const headers = { 'X-Oxblood-Token': await adminToken(request) };
  await request.post(`/api/v2/drills/${id}/teams`, { headers, data: { count: 4 } });
  await signInAsAdmin(page);
  await page.goto(`/app/players?drill=${id}`);
  const stamp = Date.now().toString(36);
  const box = page.getByLabel('Player names');

  // A mistyped team is named before anything is created.
  await box.fill(`Ana ${stamp}, Alpha\nBen ${stamp}, Elpha`);
  await expect(page.getByRole('alert')).toContainText('there is no team called "Elpha"');
  await expect(page.getByRole('button', { name: /Create \d* ?accounts?/ })).toBeDisabled();

  // Names without a team go to the team picked above the box; the rest go where they are told.
  await box.fill(`Ana ${stamp}, Alpha\nBen ${stamp}, bravo\nCara ${stamp}, Charlie\nDan ${stamp}`);
  await expect(page.getByText('4 players (Alpha 2, Bravo 1, Charlie 1)')).toBeVisible();
  await page.getByRole('button', { name: 'Create 4 accounts' }).click();
  const sheet = page.getByRole('status', { name: 'New player accounts' });
  await expect(sheet.getByText('4 accounts created and enrolled')).toBeVisible();
  await expect(sheet.getByText('Each player is asked to choose their own password')).toBeVisible();
  await expect(page.getByText('4 / 10 enrolled')).toBeVisible();

  const teams = (await (await request.get(`/api/v2/drills/${id}/teams`, { headers })).json()).teams as { name: string; member_count: number }[];
  expect(Object.fromEntries(teams.map((t) => [t.name, t.member_count]))).toEqual({ Alpha: 2, Bravo: 1, Charlie: 1, Delta: 0 });

  // Too many for the roster is refused up front.
  await box.fill(Array.from({ length: 7 }, (_, i) => `Extra ${i} ${stamp}`).join('\n'));
  await expect(page.getByText('Only 6 seats left.')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Create 7 accounts' })).toBeDisabled();
});

test('a generated password must be replaced at first sign-in', async ({ page, request }) => {
  const id = await createDrill(request, uniqueName('E2E first login'), await firstScenarioId(request));
  const headers = { 'X-Oxblood-Token': await adminToken(request) };
  const stamp = Date.now().toString(36);
  const made = await request.post(`/api/v2/drills/${id}/participants/bulk`, { headers, data: { names: [`Pat ${stamp}`], side: 'red' } });
  expect(made.ok()).toBeTruthy();
  const { username, password } = (await made.json()).players[0];

  await page.goto('/app/login');
  await page.getByLabel('Username').fill(username);
  await page.getByLabel('Password').fill(password);
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page).toHaveURL(/\/app\/change-password$/);
  await expect(page.getByRole('heading', { name: 'Choose your password' })).toBeVisible();

  // There is no way around it: other pages send the player straight back.
  await page.goto('/app/mission');
  await expect(page).toHaveURL(/\/app\/change-password$/);

  await page.getByLabel('Current password', { exact: true }).fill(password);
  await page.getByLabel('New password', { exact: true }).fill('short');
  await expect(page.getByRole('alert')).toContainText('at least 10 characters');
  await page.getByLabel('New password', { exact: true }).fill('My-Own-Passw0rd');
  await page.getByLabel('Repeat the new password').fill('My-Own-Passw0rd');
  await page.getByLabel('Current password', { exact: true }).fill('not-the-password');
  await page.getByRole('button', { name: 'Save and continue' }).click();
  await expect(page.getByRole('alert')).toContainText('current password is not correct');
  await page.getByLabel('Current password', { exact: true }).fill(password);
  await page.getByRole('button', { name: 'Save and continue' }).click();
  await expect(page).toHaveURL(/\/app\/mission$/); // now an ordinary player

  // The handed-out password no longer works; the new one does and needs no further change.
  expect((await request.post('/api/v1/auth/login', { data: { sub: username, password } })).status()).toBe(401);
  const again = await (await request.post('/api/v1/auth/login', { data: { sub: username, password: 'My-Own-Passw0rd' } })).json();
  expect(again.must_change_password).toBe(false);
  expect(again.role).toBe('red');
});

test('the Players page lists every player and leads to their exercise', async ({ page, request }) => {
  const title = uniqueName('E2E all players');
  const id = await createDrill(request, title, await firstScenarioId(request));
  const red = await createPlayer(request, 'red');
  const blue = await createPlayer(request, 'blue');
  await enroll(request, id, red.id, 'red');
  await signInAsAdmin(page);
  await page.getByRole('link', { name: 'Players', exact: true }).click();

  const list = page.getByRole('region', { name: 'All players' });
  const redRow = list.getByRole('row').filter({ hasText: red.sub });
  await expect(redRow).toContainText('Scheduled');
  await expect(redRow).toContainText('never');
  await expect(list.getByRole('row').filter({ hasText: blue.sub })).toContainText('Not in an exercise');
  if (process.env.SHOT) await page.screenshot({ path: process.env.SHOT });

  await list.getByLabel('Find a player').fill(red.sub);
  await expect(list.getByRole('row')).toHaveCount(2); // the heading and one player
  await list.getByLabel('Side').selectOption('blue');
  await expect(list.getByText('No players match')).toBeVisible();
  await list.getByLabel('Side').selectOption('all');

  await redRow.getByRole('link', { name: title }).click();
  await expect(page).toHaveURL(new RegExp(`/players\\?drill=${id}$`));
  await expect(page.getByText('1 / 10 enrolled')).toBeVisible();
  await page.getByRole('tab', { name: 'All players' }).click();
  await expect(list.getByRole('row').filter({ hasText: red.sub })).toBeVisible();
  await page.getByRole('tab', { name: 'By exercise' }).click(); // back to the same exercise
  await expect(page).toHaveURL(new RegExp(`/players\\?drill=${id}$`));
  await expect(page.getByText('1 / 10 enrolled')).toBeVisible();
  await page.goBack(); // tabs add no steps to the history
  await expect(page).toHaveURL(/\/players$/);
  await expect(list).toBeVisible();
});

test('an operator gives a player a new password, and unsaved passwords survive another page', async ({ page, request }) => {
  const id = await createDrill(request, uniqueName('E2E new password'), await firstScenarioId(request));
  await signInAsAdmin(page);
  await page.goto(`/app/players?drill=${id}`);
  const stamp = Date.now().toString(36);
  const username = `jose.${stamp}`;
  await page.getByLabel('Player names').fill(`José ${stamp}\nJosé ${stamp}`);
  await expect(page.getByRole('list', { name: 'Check these names' })).toContainText('2 times');
  await page.getByLabel('Player names').fill(`José ${stamp}`);
  await page.getByRole('button', { name: 'Create 1 account' }).click();
  const sheet = page.getByRole('status', { name: 'New player accounts' });
  const first = await sheet.locator('td').nth(2).innerText();
  await expect(sheet.getByRole('cell', { name: username, exact: true })).toBeVisible();

  // Another page and back: the password is still there.
  await page.getByRole('link', { name: 'Exercises', exact: true }).click();
  await page.goBack();
  await expect(sheet.getByText(first)).toBeVisible();

  // The list shows the new password, not the one that stopped working.
  await page.getByRole('button', { name: `New password for ${username}` }).click();
  await page.getByRole('button', { name: 'Give a new password' }).click();
  const second = await page.getByRole('dialog').locator('p.font-mono').innerText();
  expect(second).not.toBe(first);
  await page.getByRole('dialog').getByRole('button', { name: 'Done' }).click();
  await expect(sheet.getByText(second)).toBeVisible();
  await expect(sheet.getByText(first)).toHaveCount(0);
  const signIn = (password: string) => request.post('/api/v1/auth/login', { data: { sub: username, password } });
  expect((await signIn(first)).status()).toBe(401);
  expect((await signIn(second)).status()).toBe(200);

  // Done puts them away; removing the player asks first.
  await sheet.getByRole('button', { name: 'Done' }).click();
  await expect(sheet).toHaveCount(0);
  await page.getByRole('button', { name: `Remove ${username} from the exercise` }).click();
  const ask = page.getByRole('dialog', { name: `Remove ${username} from this exercise?` });
  await ask.getByRole('button', { name: 'Cancel' }).click();
  await expect(page.getByText('1 / 10 enrolled')).toBeVisible();
  await page.getByRole('button', { name: `Remove ${username} from the exercise` }).click();
  await ask.getByRole('button', { name: 'Remove', exact: true }).click();
  await expect(page.getByText('0 / 10 enrolled')).toBeVisible();
});

test('teams come with a schedule, take test players, and can be undone', async ({ page, request }) => {
  const id = await createDrill(request, uniqueName('E2E undo teams'), await firstScenarioId(request));
  const headers = { 'X-Oxblood-Token': await adminToken(request) };
  await signInAsAdmin(page);
  await page.goto(`/app/players?drill=${id}`);
  await page.getByLabel('Number of teams').selectOption('4');
  await page.getByRole('button', { name: 'Create teams' }).click();
  await page.getByRole('tab', { name: 'Test players' }).click();
  await page.getByRole('button', { name: 'Add test players' }).click();
  await expect(page.getByText('2 of 2 enrolled players are in a team.')).toBeVisible();
  await expect(page.getByRole('status', { name: 'New player accounts' }).getByRole('cell', { name: 'Charlie' })).toBeVisible(); // Alpha plays Charlie
  expect((await (await request.get(`/api/v2/drills/${id}/rounds`, { headers })).json()).rounds).toHaveLength(2);

  await page.getByRole('button', { name: 'Remove the teams' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Remove the teams' }).click();
  await expect(page.getByRole('button', { name: 'Create teams' })).toBeVisible();
  await expect(page.getByText('2 / 10 enrolled')).toBeVisible();
  await expect(page.getByText('Both sides have players.')).toBeVisible();
});
