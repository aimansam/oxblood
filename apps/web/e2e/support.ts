import { type APIRequestContext, type Page, expect } from '@playwright/test';

export const ADMIN = { sub: 'admin', password: 'Admin12345!' };
export const RED = { sub: 'redplayer', password: 'Player12345!' };

export async function signIn(page: Page, user: { sub: string; password: string }) {
  await page.goto('/app/login');
  await page.getByLabel('Username').fill(user.sub);
  await page.getByLabel('Password').fill(user.password);
  await page.getByRole('button', { name: 'Sign in' }).click();
}

export async function signInAsAdmin(page: Page) {
  await signIn(page, ADMIN);
  await expect(page.getByRole('heading', { name: 'Overview' })).toBeVisible();
}

export async function adminToken(request: APIRequestContext): Promise<string> {
  const res = await request.post('/api/v1/auth/login', { data: ADMIN });
  return (await res.json()).token;
}

const unique = () => `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
export const uniqueName = (prefix: string) => `${prefix} ${unique()}`;

/** Create a drill through the API (faster than the wizard when a test just needs one). */
export async function createDrill(request: APIRequestContext, title: string, scenarioId: number | null = null) {
  const token = await adminToken(request);
  const res = await request.post('/api/v2/drills', {
    headers: { 'X-Oxblood-Token': token },
    data: { title, drill_type: 'individual', duration_limit_minutes: 60, max_participants: 10, scenario_id: scenarioId },
  });
  expect(res.ok()).toBeTruthy();
  return (await res.json()).drill_id as number;
}

export async function firstScenarioId(request: APIRequestContext): Promise<number> {
  const res = await request.get('/api/v1/scenarios', { headers: { 'X-Oxblood-Token': await adminToken(request) } });
  return (await res.json()).items[0].id;
}

/** Create a player account and return its id and a login helper. */
export async function createPlayer(request: APIRequestContext, side: 'red' | 'blue') {
  const sub = `${side}${Date.now().toString(36)}${Math.random().toString(36).slice(2, 5)}`;
  const password = 'Player12345!';
  const token = await adminToken(request);
  const created = await request.post('/api/v1/auth/users', { headers: { 'X-Oxblood-Token': token }, data: { sub, password, role: side } });
  expect(created.ok()).toBeTruthy();
  const id = (await created.json()).id as number;
  return { sub, password, id, side };
}

export async function playerToken(request: APIRequestContext, user: { sub: string; password: string }): Promise<string> {
  const res = await request.post('/api/v1/auth/login', { data: { sub: user.sub, password: user.password } });
  return (await res.json()).token;
}

export async function enroll(request: APIRequestContext, drillId: number, userId: number, role: 'red' | 'blue') {
  const token = await adminToken(request);
  const res = await request.post(`/api/v2/drills/${drillId}/participants`, { headers: { 'X-Oxblood-Token': token }, data: { user_id: userId, role } });
  expect(res.ok()).toBeTruthy();
}

/** Prepare the range and start the exercise: flags score only while it is live. Stop it with `stopDrill`. */
export async function goLive(request: APIRequestContext, drillId: number) {
  const headers = { 'X-Oxblood-Token': await adminToken(request) };
  expect((await request.post(`/api/v2/drills/${drillId}/prepare`, { headers })).ok()).toBeTruthy();
  const status = async () => (await (await request.get(`/api/v2/drills/${drillId}`, { headers })).json()).environment_config?.provision_status;
  await expect.poll(status, { timeout: 45_000 }).toBe('started');
  expect((await request.post(`/api/v2/drills/${drillId}/start`, { headers })).ok()).toBeTruthy();
}

export async function stopDrill(request: APIRequestContext, drillId: number) {
  await request.post(`/api/v2/drills/${drillId}/stop`, { headers: { 'X-Oxblood-Token': await adminToken(request) } });
}
