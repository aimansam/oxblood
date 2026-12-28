import { expect, test } from '@playwright/test';
import { adminToken, createDrill, signInAsAdmin, uniqueName } from './support';

test('a scenario needed by an exercise cannot be uninstalled; afterwards it can, and it stays away', async ({ page, request }) => {
  const headers = { 'X-Oxblood-Token': await adminToken(request) };
  const items = async () => (await (await request.get('/api/v1/scenarios', { headers })).json()).items as { id: number; name: string }[];
  const hospital = (await items()).find((s) => s.name === 'hospital-pantai-damai')!;
  const title = uniqueName('Hospital day');
  const id = await createDrill(request, title, hospital.id);
  // The e2e stack has no Proxmox client for templates; say that everything is there.
  await page.route('**/api/v1/admin/scenarios/installable', async (route) => {
    const body = await (await route.fetch()).json();
    for (const s of body.scenarios) Object.assign(s, { status: 'ready' });
    await route.fulfill({ json: { ...body, templates_error: null } });
  });
  try {
    await signInAsAdmin(page);
    await page.goto('/app/organizations');
    await page.getByRole('button', { name: 'Manage scenarios' }).click();
    const row = page.getByRole('dialog').getByRole('listitem').filter({ hasText: 'Hospital Pantai Damai' });
    await expect(row.getByRole('link', { name: title })).toHaveAttribute('href', `/app/exercises?drill=${id}`);
    await expect(row.getByRole('button', { name: 'Uninstall' })).toBeDisabled();
    expect((await request.post('/api/v1/admin/scenarios/hospital-pantai-damai/uninstall', { headers })).status()).toBe(409);

    for (const drill of (await (await request.get('/api/v2/drills?limit=200', { headers })).json()).drills as { id: number; scenario_id: number; status: string }[])
      if (drill.scenario_id === hospital.id && drill.status === 'scheduled') await request.post(`/api/v2/drills/${drill.id}/stop`, { headers });
    await page.reload();
    await page.getByRole('button', { name: 'Manage scenarios' }).click();
    await row.getByRole('button', { name: 'Uninstall' }).click();
    const confirm = page.getByRole('dialog', { name: 'Uninstall Hospital Pantai Damai?' });
    await confirm.getByRole('button', { name: 'Uninstall' }).click();
    await expect(row.getByText('Hospital Pantai Damai is uninstalled.')).toBeVisible();
    await page.getByRole('dialog').getByRole('button', { name: 'Close' }).last().click();
    await expect(page.getByRole('link', { name: /Hospital Pantai Damai/ })).toHaveCount(0);

    // The same sync the server does at every start.
    await request.post('/api/v1/admin/sync-scenarios', { headers });
    expect((await items()).map((s) => s.name)).not.toContain('hospital-pantai-damai');
  } finally {
    await request.post(`/api/v2/drills/${id}/stop`, { headers });
    await request.post('/api/v1/scenarios/hospital-pantai-damai/restore', { headers });
  }
});
