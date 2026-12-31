import { expect, test } from '@playwright/test';
import { adminToken, createDrill, createPlayer, enroll, goLive, playerToken, signIn, signInAsAdmin, uniqueName } from './support';

test('play a whole exercise: prepare, start, a player scores from the map, pause, resume, stop', async ({ browser, request }) => {
  test.setTimeout(120_000);
  const problems: string[] = [];
  const watch = (who: string, page: import('@playwright/test').Page) => {
    page.on('pageerror', (e) => problems.push(`[${who}] pageerror: ${e.message}`));
    page.on('response', (r) => r.status() >= 500 && problems.push(`[${who}] http ${r.status()} ${r.request().method()} ${r.url()}`));
  };

  const headers = { 'X-Oxblood-Token': await adminToken(request) };
  const scenarios = (await (await request.get('/api/v1/scenarios', { headers })).json()).items as { id: number; name: string }[];
  const scenario = scenarios.find((s) => s.name === 'bank-harimau') ?? scenarios[0];
  const title = uniqueName('Lifecycle');
  const made = await request.post('/api/v2/drills', { headers, data: { title, drill_type: 'individual', duration_limit_minutes: 60, max_participants: 10, scenario_id: scenario.id } });
  const id = (await made.json()).drill_id as number;
  const red = await createPlayer(request, 'red');
  const blue = await createPlayer(request, 'blue');
  await enroll(request, id, red.id, 'red');
  await enroll(request, id, blue.id, 'blue');

  const operatorCtx = await browser.newContext();
  const operator = await operatorCtx.newPage();
  watch('operator', operator);
  try {
    await signInAsAdmin(operator);
    await operator.goto(`/app/exercises?drill=${id}`);
    await operator.getByRole('button', { name: 'Prepare range' }).click();
    await expect(operator.getByRole('button', { name: 'Start', exact: true })).toBeVisible({ timeout: 45_000 });
    await expect(operator.getByText('Ready', { exact: true }).first()).toBeVisible();
    await operator.getByRole('button', { name: 'Start', exact: true }).click();
    await expect(operator.getByText('Live', { exact: true }).first()).toBeVisible({ timeout: 15_000 });

    await operator.getByRole('link', { name: 'Open live range' }).first().click();
    await expect(operator).toHaveURL(new RegExp(`/app/live/${id}`));
    await expect(operator.getByLabel('Submit a flag')).toHaveCount(0); // operators do not submit flags

    // The player enters the map; the flag form must be on top of it, not buried under the map layer.
    const playerCtx = await browser.newContext();
    const player = await playerCtx.newPage();
    watch('player', player);
    await signIn(player, red);
    await expect(player).toHaveURL(/\/app\/mission$/);
    // Hold the map back until the flag is typed: the text must survive the map finishing its load.
    let showMap = () => {};
    const mapHeld = new Promise<void>((resolve) => (showMap = resolve));
    await player.route('**/threat-map*', async (route) => {
      await mapHeld;
      await route.continue();
    });
    await player.getByRole('link', { name: 'Open the map' }).click();
    await expect(player).toHaveURL(new RegExp(`/app/live/${id}`));
    const mission = player.getByRole('region', { name: 'Mission' });
    await expect(mission).toBeVisible();
    await expect(mission.getByText('Objectives')).toBeVisible();
    await expect(mission.getByText(/blue console/i)).toHaveCount(0); // a red player sees only red objectives
    const flagBox = player.getByLabel('Flag', { exact: true });
    await expect(flagBox).toBeVisible();
    await expect(player.getByText('Loading the map')).toBeVisible();
    await flagBox.fill('FLAG{bank_web_user}');
    showMap();
    await expect(player.getByText('Loading the map')).toHaveCount(0);
    // Shared range machines are visible to players, so the map is rendered instead of the empty state.
    await expect(player.getByText('No machines are assigned to your team')).toHaveCount(0);
    await expect(flagBox).toHaveValue('FLAG{bank_web_user}');
    await player.getByRole('button', { name: 'Submit', exact: true }).click();
    await expect(player.getByText(/First blood! \+\d+ pts/)).toBeVisible({ timeout: 8_000 });
    await playerCtx.close();

    await operator.goto(`/app/exercises?drill=${id}`);
    await operator.getByRole('button', { name: 'Pause' }).click();
    await expect(operator.getByText('Paused', { exact: true }).first()).toBeVisible({ timeout: 10_000 });
    await operator.getByRole('button', { name: 'Resume' }).click();
    await expect(operator.getByText('Live', { exact: true }).first()).toBeVisible({ timeout: 10_000 });
    await operator.getByRole('button', { name: 'Stop', exact: true }).click();
    const confirm = operator.getByRole('dialog');
    if (await confirm.count()) await confirm.getByRole('button', { name: /Stop|Confirm|Yes/ }).last().click();
    await expect(operator.getByText('Completed', { exact: true }).first()).toBeVisible({ timeout: 45_000 });
    // It moved to the archive, and the page followed it there.
    await expect(operator.getByRole('tab', { name: 'archive' })).toHaveAttribute('aria-selected', 'true');
    await expect(operator.getByRole('link', { name: 'Open live range' })).toHaveCount(0);
    await expect(operator.getByRole('link', { name: 'Open report' })).toBeVisible();
  } finally {
    // Free the shared environment for the other tests whatever happened above.
    await request.post(`/api/v2/drills/${id}/stop`, { headers });
    await operatorCtx.close();
  }
  expect(problems).toEqual([]);
});

test('the wizard prepares a range and "Open live range" takes the operator into it', async ({ page, request }) => {
  const title = uniqueName('Wizard live');
  const headers = { 'X-Oxblood-Token': await adminToken(request) };
  await signInAsAdmin(page);
  await page.goto('/app/exercises');
  await page.getByRole('button', { name: 'New exercise' }).first().click();
  const dialog = page.getByRole('dialog');
  await dialog.getByRole('option').first().click();
  await dialog.getByRole('button', { name: 'Next' }).click();
  await dialog.getByLabel('Title').fill(title);
  await dialog.getByRole('button', { name: 'Next' }).click();
  await dialog.getByRole('button', { name: 'Next' }).click(); // Format
  await dialog.getByRole('button', { name: 'Next' }).click(); // Setup -> Snapshots
  await dialog.getByRole('button', { name: 'Prepare range' }).click();
  await page.getByRole('button', { name: /Prepare|Create/ }).last().click(); // "not start-ready, prepare anyway?"
  try {
    const open = dialog.getByRole('button', { name: 'Open live range' });
    await expect(open).toBeEnabled({ timeout: 45_000 });
    await open.click();
    await expect(page).toHaveURL(/\/app\/live\/\d+$/);
    await expect(page.getByLabel('Back to exercises')).toBeVisible();
  } finally {
    const list = await (await request.get('/api/v2/drills', { headers })).json();
    for (const d of list.drills.filter((x: { title: string }) => x.title === title)) {
      await request.post(`/api/v2/drills/${d.id}/stop`, { headers });
    }
  }
});


test('the Provision step keeps every new password, warns before losing them, and starts the exercise', async ({ page, request }) => {
  test.setTimeout(90_000);
  const title = uniqueName('Wizard start');
  const headers = { 'X-Oxblood-Token': await adminToken(request) };
  await signInAsAdmin(page);
  await page.goto('/app/exercises');
  await page.getByRole('button', { name: 'New exercise' }).first().click();
  const dialog = page.getByRole('dialog', { name: 'New exercise' });
  await dialog.getByRole('option').first().click();
  await dialog.getByRole('button', { name: 'Next' }).click();
  await dialog.getByLabel('Title').fill(title);
  for (let i = 0; i < 3; i++) await dialog.getByRole('button', { name: 'Next' }).click();

  // A refused build says why and can be retried, instead of looking like it is still building.
  await page.route('**/api/v2/drills/*/prepare', (route) => route.fulfill({ status: 409, json: { detail: 'Another exercise is using the range.' } }), { times: 1 });
  await dialog.getByRole('button', { name: 'Prepare range' }).click();
  await page.getByRole('button', { name: /Prepare|Create/ }).last().click();
  try {
    await expect(dialog.getByText('The build could not start')).toBeVisible();
    await expect(dialog.getByText('Another exercise is using the range.')).toBeVisible();
    await dialog.getByRole('button', { name: 'Retry' }).click();
    await expect(dialog.getByText('The range is ready')).toBeVisible({ timeout: 45_000 });

    // Ready, but nobody is in: Start says what is missing.
    const start = dialog.getByRole('button', { name: 'Start exercise' });
    await expect(dialog.getByText('Enroll at least one Red and Blue participant.')).toBeVisible();
    await expect(start).toBeDisabled();

    // Two batches of test players: the first passwords stay on screen.
    await dialog.getByRole('tab', { name: 'Test players' }).click();
    const accounts = dialog.getByRole('status', { name: 'New player accounts' });
    await dialog.getByRole('button', { name: 'Add test players' }).click();
    const first = await accounts.getByText(/^test\.red\./).innerText();
    await dialog.getByRole('button', { name: 'Add test players' }).click();
    await expect(accounts.getByText('4 accounts created and enrolled')).toBeVisible();
    await expect(accounts.getByText(first, { exact: true })).toBeVisible();

    // Leaving with passwords nobody saved asks first; once downloaded, it does not.
    await page.keyboard.press('Escape');
    const warning = page.getByRole('dialog', { name: 'Leave without saving the passwords?' });
    await expect(warning).toBeVisible();
    await warning.getByRole('button', { name: 'Cancel' }).click();
    await expect(accounts.getByText(first, { exact: true })).toBeVisible();
    const download = page.waitForEvent('download');
    await accounts.getByRole('button', { name: 'Download CSV' }).click();
    await download;

    await expect(start).toBeEnabled({ timeout: 15_000 });
    await start.click();
    await expect(page).toHaveURL(/\/app\/live\/\d+$/);
    const list = await (await request.get('/api/v2/drills', { headers })).json();
    expect(list.drills.find((d: { title: string }) => d.title === title).status).toBe('active');
  } finally {
    const list = await (await request.get('/api/v2/drills', { headers })).json();
    for (const d of list.drills.filter((x: { title: string }) => x.title === title)) {
      await request.post(`/api/v2/drills/${d.id}/stop`, { headers });
    }
  }
});


test('the exercise card says why Start is refused and can add test players', async ({ page, request }) => {
  const headers = { 'X-Oxblood-Token': await adminToken(request) };
  const scenarios = (await (await request.get('/api/v1/scenarios', { headers })).json()).items as { id: number; name: string }[];
  const scenario = scenarios.find((s) => s.name === 'bank-harimau') ?? scenarios[0];
  const title = uniqueName('Blockers');
  const made = await request.post('/api/v2/drills', { headers, data: { title, drill_type: 'individual', duration_limit_minutes: 60, max_participants: 10, scenario_id: scenario.id } });
  const id = (await made.json()).drill_id as number;
  await enroll(request, id, (await createPlayer(request, 'red')).id, 'red'); // no Blue player on purpose
  try {
    await signInAsAdmin(page);
    await page.goto(`/app/exercises?drill=${id}`);
    await page.getByRole('button', { name: 'Prepare range' }).click();
    await expect(page.getByRole('button', { name: 'Start', exact: true })).toBeVisible({ timeout: 45_000 });
    await expect(page.getByText('Start will be refused until:')).toBeVisible({ timeout: 15_000 });
    await expect(page.getByText(/Blue/)).toBeVisible();
    // Starting now explains instead of failing with a bare 409 ...
    await page.getByRole('button', { name: 'Start', exact: true }).click();
    await expect(page.getByText(/Cannot start yet/)).toBeVisible();
    // ... and the card points at the Players screen, where one click adds test players.
    await page.getByRole('link', { name: 'Add players' }).click();
    await expect(page).toHaveURL(new RegExp(`/app/players\\?drill=${id}`));
    await expect(page.getByText('Start needs a Blue player.')).toBeVisible();
    await page.getByRole('tab', { name: 'Test players' }).click();
    await page.getByRole('button', { name: 'Add test players' }).click();
    await expect(page.getByRole('status', { name: 'New player accounts' }).getByText(/test\.blue\./).first()).toBeVisible();
    await expect(page.getByText('Both sides have players.')).toBeVisible();
    await page.goto(`/app/exercises?drill=${id}`);
    await expect(page.getByText('Start will be refused until:')).toHaveCount(0, { timeout: 15_000 });
    await page.getByRole('button', { name: 'Start', exact: true }).click();
    await expect(page.getByText('Live', { exact: true }).first()).toBeVisible({ timeout: 15_000 });
  } finally {
    await request.post(`/api/v2/drills/${id}/stop`, { headers });
  }
});


test('a team competition is set up in the wizard, players join while the range builds, and the accounts are destroyed after cleanup', async ({ page, request }) => {
  test.setTimeout(120_000);
  const title = uniqueName('Wizard teams');
  const headers = { 'X-Oxblood-Token': await adminToken(request) };
  await signInAsAdmin(page);
  // This exercises the "one range per match, not selectable" path, which needs a scenario whose
  // router cannot be copied. Rather than couple the test to whichever real scenario uses an
  // OPNsense router (the bank now uses a Linux router and can be copied, and the hospital is the
  // uninstall subject of organizations.spec.ts), force the preflight to report copies unsupported
  // with the real OPNsense reason, exactly as the server would for such a scenario.
  await page.route('**/api/v2/drills/scenario-preflight/*', async (route) => {
    const body = await (await route.fetch()).json();
    await route.fulfill({
      json: {
        ...body,
        copies_supported: false,
        copies_note:
          "Range copy 2 is not possible: 'router_fw' uses an OPNsense image whose VLANs are fixed. Use a router image configured at seed time.",
      },
    });
  });
  await page.goto('/app/exercises');
  await page.getByRole('button', { name: 'New exercise' }).first().click();
  const dialog = page.getByRole('dialog');
  // Any scenario works now that the preflight is forced; take the first card.
  await dialog.getByRole('option').first().click();
  await dialog.getByRole('button', { name: 'Next' }).click();
  await dialog.getByLabel('Title').fill(title);
  await dialog.getByLabel('Max participants').fill('8');
  await dialog.getByRole('button', { name: 'Next' }).click();

  // Format: a team competition with 4 teams. This scenario's router cannot make copies, so one range per
  // match is offered but not selectable, with the reason.
  await dialog.getByRole('button', { name: /Team competition/ }).click();
  await expect(dialog.getByText('About 2 players each')).toBeVisible(); // 4 teams is the default; 8 seats
  await expect(dialog.locator('option:disabled')).toContainText('not possible for this scenario');
  await expect(dialog.getByText(/OPNsense/)).toBeVisible();
  await expect(dialog.getByText(/Delete the accounts made for this exercise/)).toBeVisible();
  await dialog.getByRole('button', { name: 'Next' }).click();
  await dialog.getByRole('button', { name: 'Next' }).click(); // Setup -> Snapshots
  await dialog.getByRole('button', { name: 'Prepare range' }).click();
  await page.getByRole('button', { name: /Prepare|Create/ }).last().click();

  // While the range builds: accounts from pasted names, each to their team.
  const players = dialog.getByRole('region', { name: 'Players', exact: true });
  await expect(players).toBeVisible();
  await expect(dialog.getByText('The range is ready')).toBeVisible({ timeout: 45_000 });
  const stamp = Date.now().toString(36);
  await players.getByLabel('Player names').fill(`Zed ${stamp}, Alpha\nYan ${stamp}, Bravo`);
  await players.getByRole('button', { name: 'Create 2 accounts' }).click();
  await expect(players.getByRole('status', { name: 'New player accounts' }).getByText(`zed.${stamp}`)).toBeVisible();
  await expect(players.getByText('2 / 8 enrolled')).toBeVisible();

  // The format landed before the range was prepared.
  const list = await (await request.get('/api/v2/drills', { headers })).json();
  const drill = list.drills.find((d: { title: string }) => d.title === title);
  expect(drill.drill_type).toBe('team');
  expect((await (await request.get(`/api/v2/drills/${drill.id}/teams`, { headers })).json()).teams).toHaveLength(4);
  expect((await (await request.get(`/api/v2/drills/${drill.id}/rounds`, { headers })).json()).rounds).toHaveLength(2);

  // Cleaning up the range destroys the accounts made for it, and keeps a final roster.
  const usersBefore = JSON.stringify(await (await request.get('/api/v1/auth/users', { headers })).json());
  expect(usersBefore).toContain(`zed.${stamp}`);
  expect((await request.post(`/api/v2/drills/${drill.id}/stop`, { headers })).ok()).toBeTruthy();
  const usersAfter = JSON.stringify(await (await request.get('/api/v1/auth/users', { headers })).json());
  expect(usersAfter).not.toContain(`zed.${stamp}`);
  expect(usersAfter).not.toContain(`yan.${stamp}`);
  const after = await (await request.get(`/api/v2/drills/${drill.id}`, { headers })).json();
  expect(after.environment_config.final_roster.map((r: { username: string }) => r.username).sort()).toEqual([`yan.${stamp}`, `zed.${stamp}`]);
});

test('a player keeps their result after their account is destroyed', async ({ page, request }) => {
  test.setTimeout(90_000);
  const headers = { 'X-Oxblood-Token': await adminToken(request) };
  const scenarios = (await (await request.get('/api/v1/scenarios', { headers })).json()).items as { id: number; name: string }[];
  const id = await createDrill(request, uniqueName('Kept results'), scenarios.find((s) => s.name === 'bank-harimau')!.id);
  const made = (await (await request.post(`/api/v2/drills/${id}/participants/test`, { headers })).json()).players as { username: string; password: string; role: string }[];
  const red = made.find((p) => p.role === 'red')!;
  try {
    await goLive(request, id);
    const token = await playerToken(request, { sub: red.username, password: red.password });
    const flag = await request.post('/api/v2/submissions?user_id=0', { headers: { 'X-Oxblood-Token': token }, data: { drill_id: id, lab_flag_id: 0, flag_value: 'FLAG{bank_web_user}', hints_used: 0 } });
    expect((await flag.json()).is_correct).toBe(true);
  } finally {
    await request.post(`/api/v2/drills/${id}/stop`, { headers });
  }
  expect(JSON.stringify(await (await request.get('/api/v1/auth/users', { headers })).json())).not.toContain(red.username);

  await signInAsAdmin(page);
  await page.goto(`/app/reports/${id}`);
  await expect(page.getByText(/^Red won with \d+ points/)).toBeVisible();
  await expect(page.getByRole('region', { name: 'Players' }).getByRole('row').filter({ hasText: red.username })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Key moments' }).getByRole('listitem').filter({ hasText: 'Captured' })).toContainText(red.username);
  await expect(page.getByText('1 player never submitted anything')).toBeVisible();
  // On paper: no menu, and everything below the fold is there too.
  await page.emulateMedia({ media: 'print' });
  await expect(page.getByRole('navigation', { name: 'Primary' })).toBeHidden();
  expect(await page.locator('main').evaluate((main) => main.scrollHeight - main.clientHeight)).toBeLessThanOrEqual(1);
  await page.emulateMedia({ media: null });
  const download = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Results (CSV)' }).click();
  expect((await download).suggestedFilename()).toMatch(/^results-.*\.csv$/);
  await page.getByRole('link', { name: 'Reports', exact: true }).first().click();
  await expect(page.getByRole('main').getByRole('listitem').filter({ has: page.locator(`a[href$="/reports/${id}"]`) })).toContainText('Red won');
  await page.goto(`/app/scoreboard?drill=${id}`);
  await expect(page.getByRole('row').filter({ hasText: red.username })).toBeVisible();
});
