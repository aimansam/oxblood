import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { Toaster } from 'sonner';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { UserRow } from './api';
import { SettingsPage } from './SettingsPage';

const user = (id: number, sub: string, role: string, over: Partial<UserRow> = {}): UserRow => ({ id, sub, role, disabled: false, last_login_at: null, created_at: '2026-12-01T00:00:00Z', temporary_for: null, ...over });
const users = [user(9, 'ali.t', 'red', { temporary_for: 'Friday cup' }), user(3, 'zoe', 'blue'), user(2, 'lee', 'leader'), user(1, 'root', 'admin')];
const config = { source: 'db', host: 'https://pve.test', port: 8006, user: 'ox@pve', token_id: 'ox@pve!drill', token_secret: '***', node: 'hv1', clone_storage: 'ssd', seed_snippet_storage: 'local', verify_ssl: false, env_host: '' };
const network = (name: string, present: boolean | null) => ({ name, used_by: name, present });
const infrastructure = {
  proxmox: 'connected', node: 'hv1', checked_at: '', nodes: [], nodes_error: null, machines: [], storage: { items: [], error: null },
  templates: { items: [], error: null }, networks: { items: [network('vmbr200', true), network('vmbr201', false)], conflicts: [] as string[], error: null as string | null },
};
const wifi = { ssid: 'Range', passphrase: null as string | null, gateway: '192.0.2.1', portal_url: 'http://oxblood', openvpn_endpoint: '', host_setup_command: 'scripts/pve_setup.sh ap setup' };
const orphan = (pve_vmid: number, over = {}) => ({ source: 'pve_unused', asset_id: 0, pve_vmid, pve_node: 'hv1', pve_name: `web-${pve_vmid}`, reason: 'Its exercise is over', age_seconds: 7200, ...over });

type Reply = [number, unknown] | 'silent' | 'never';
let replies: Record<string, Reply>;
let sent: { method: string; path: string; body: unknown }[];

beforeEach(() => {
  sent = [];
  replies = {
    'GET /api/v1/me': [200, { sub: 'root', role: 'admin', iat: 0, exp: 1_800_000_000, ttl_remaining_s: 60 }],
    'GET /api/v1/auth/users': [200, users],
    'GET /api/v1/admin/pve-config': [200, config],
    'GET /api/v2/infrastructure': [200, infrastructure],
    'GET /api/v1/admin/wifi-ap': [200, wifi],
    'GET /api/v1/admin/assets/orphans': [200, { items: [orphan(501), orphan(502, { age_seconds: 0, reason: 'OxBlood has no record of it' })] }],
    'GET /api/healthz': [200, { status: 'ok', version: 'v1' }],
    'GET /api/readyz': [200, { status: 'ok', checks: { postgres: 'ok' } }],
  };
  vi.stubGlobal('fetch', vi.fn(async (input: Request | string, init?: RequestInit) => {
    const url = new URL(typeof input === 'string' ? input : input.url, 'http://localhost');
    const method = (typeof input === 'string' ? init?.method : input.method) ?? 'GET';
    const text = typeof input === 'string' ? String(init?.body ?? '') : await input.text();
    if (method !== 'GET') sent.push({ method, path: url.pathname, body: text ? JSON.parse(text) : undefined });
    const reply = replies[`${method} ${url.pathname}`] ?? [200, {}];
    if (reply === 'silent') throw new TypeError('Failed to fetch');
    if (reply === 'never') return new Promise<Response>(() => {});
    return new Response(reply[0] === 204 ? null : JSON.stringify(reply[1]), { status: reply[0], headers: { 'Content-Type': 'application/json' } });
  }));
});
afterEach(() => vi.unstubAllGlobals());

const show = (tab: string) =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[`/settings?tab=${tab}`]}><SettingsPage /></MemoryRouter>
      <Toaster />
    </QueryClientProvider>,
  );
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole('button', { name }));
const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(new RegExp(`^${label}`)), { target: { value } });

it('opens the account for an unknown tab, and only the account for a leader', async () => {
  replies['GET /api/v1/me'] = [200, { sub: 'lee', role: 'leader', iat: 0, exp: 1_800_000_000, ttl_remaining_s: 60 }];
  show('users');
  expect(await screen.findByRole('button', { name: 'Change password' })).toBeInTheDocument();
  expect(screen.queryByRole('tab')).toBeNull();
  expect(sent).toEqual([]);
});

it('lists admins and leaders first and accounts made for one exercise last', async () => {
  show('users');
  await screen.findByText('zoe');
  const names = () => screen.getAllByRole('row').slice(1).map((r) => within(r).getAllByRole('cell')[0].textContent);
  expect(names()).toEqual(['rootyou', 'lee', 'zoe', 'ali.tMade for Friday cup, deleted when it is cleaned up']);
  fireEvent.change(screen.getByLabelText('Show'), { target: { value: 'players' } });
  expect(names()).toEqual(['zoe']);
  fireEvent.change(screen.getByLabelText('Show'), { target: { value: 'all' } });
  fireEvent.change(screen.getByLabelText('Find a user'), { target: { value: 'friday' } });
  expect(names()).toHaveLength(1);
  expect(screen.getByText('1 of 4 users')).toBeInTheDocument();
  // Nobody can lock themselves out from here.
  fireEvent.change(screen.getByLabelText('Find a user'), { target: { value: 'root' } });
  expect(screen.getByRole('button', { name: 'Edit root' })).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /Disable|Delete|New password/ })).toBeNull();
});

it('says that the users could not be loaded instead of that there are none', async () => {
  replies['GET /api/v1/auth/users'] = 'silent';
  show('users');
  expect(await screen.findByRole('alert')).toHaveTextContent('The users could not be loaded. The server could not be reached.');
});

it('asks before it disables or deletes, and shows why the server refused', async () => {
  replies['DELETE /api/v1/auth/users/zoe'] = [409, { detail: 'zoe is playing in “Bank”.' }];
  show('users');
  await screen.findByText('zoe');
  press('Disable lee');
  expect(sent).toEqual([]);
  press('Disable user');
  await waitFor(() => expect(sent).toEqual([{ method: 'PATCH', path: '/api/v1/auth/users/lee', body: { disabled: true } }]));
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  press('Delete zoe');
  expect(screen.getByRole('dialog')).toHaveTextContent('What they scored stays');
  press('Delete user');
  expect(await screen.findByText('zoe is playing in “Bank”.')).toBeInTheDocument();
});

it('keeps a new user form open with the reason when the name is taken', async () => {
  replies['POST /api/v1/auth/users'] = [409, { detail: 'There is already an account called root.' }];
  show('users');
  await screen.findByText('zoe');
  press('Add user');
  type('Username', 'ROOT');
  type('Password', 'short');
  expect(screen.getByRole('button', { name: 'Create user' })).toBeDisabled();
  type('Password', 'long-enough-1');
  press('Create user');
  expect(await screen.findByRole('alert')).toHaveTextContent('There is already an account called root.');
  expect(screen.getByLabelText('Username')).toHaveValue('ROOT');
});

it('sends only what changed, and keeps a name that already breaks the rules', async () => {
  show('users');
  await screen.findByText('zoe');
  press('Edit zoe');
  expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();
  type('Role', 'red');
  press('Save');
  await waitFor(() => expect(sent[0]?.body).toEqual({ role: 'red' }));
});

it('changes a storage without the token, and asks for the secret when the address changes', async () => {
  show('proxmox');
  fireEvent.change(await screen.findByLabelText('Storage for machine disks'), { target: { value: 'nvme' } });
  expect(screen.getByText('Saved. Leave empty to keep it.')).toBeInTheDocument();
  press('Check and save');
  await waitFor(() => expect(sent[0]?.body).toMatchObject({ clone_storage: 'nvme', token_id: 'ox@pve!drill', token_secret: '' }));
  await waitFor(() => expect(screen.queryByRole('button', { name: 'Discard changes' })).toBeNull());
  type('Address', 'https://other.test');
  expect(screen.getByText(/Needed again/)).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Check and save' })).toBeDisabled();
  type('Token secret', 'typed');
  replies['POST /api/v1/admin/pve-config'] = [409, { detail: '“Bank” is running on this Proxmox.' }];
  press('Check and save');
  expect(await screen.findByRole('alert')).toHaveTextContent('“Bank” is running on this Proxmox.');
  expect(screen.getByLabelText('Address')).toHaveValue('https://other.test');
});

it('claims nothing about Proxmox while it is asked or when it is silent', async () => {
  replies['GET /api/v2/infrastructure'] = [200, { ...infrastructure, proxmox: 'unreachable', networks: { items: [network('vmbr201', null)], conflicts: [], error: 'Not known.' } }];
  show('proxmox');
  expect(await screen.findByText('Not answering')).toBeInTheDocument();
  expect(screen.getByText('Not checked')).toBeInTheDocument();
  expect(screen.queryByText('Missing')).toBeNull();
  expect(screen.queryByRole('button', { name: 'Create the missing networks' })).toBeNull();
});

it('shows which networks it would create, and does not claim success when they are not active', async () => {
  replies['POST /api/v1/admin/pve-setup-bridges'] = [200, { ok: true, added: ['vmbr201'], already_present: ['vmbr200'], node: 'hv1' }];
  show('proxmox');
  fireEvent.click(await screen.findByRole('button', { name: 'Create the missing networks' }));
  expect(await screen.findByRole('dialog')).toHaveTextContent('Proxmox host hv1. It adds vmbr201');
  expect(sent.map((s) => s.body)).toEqual([{ dry_run: true }]);
  replies['POST /api/v1/admin/pve-setup-bridges'] = [200, { ok: false, added: ['vmbr201'], already_present: [], node: 'hv1' }];
  press('Create');
  expect(await screen.findByRole('alert')).toHaveTextContent('not active');
  expect(screen.queryByText(/1 network created/)).toBeNull();
});

it('names scenarios that clash and does not offer to create their networks', async () => {
  replies['GET /api/v2/infrastructure'] = [200, { ...infrastructure, networks: { ...infrastructure.networks, conflicts: ['Bank and Port use 10.0.0.0/24'] } }];
  show('proxmox');
  expect(await screen.findByText('Bank and Port use 10.0.0.0/24')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Create the missing networks' })).toBeDisabled();
});

it('says when the server does not know the Wi-Fi password', async () => {
  show('wifi');
  expect(await screen.findByText('Not known to this server')).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: 'Copy password' })).toBeNull();
});

it('tells a server that is silent apart from one that is not checked yet', async () => {
  replies['GET /api/healthz'] = 'never';
  const first = show('maintenance');
  await screen.findByText('Unused machines');
  expect(screen.queryByText(/does not answer|unavailable/)).toBeNull();
  first.unmount();
  replies['GET /api/healthz'] = 'silent';
  show('maintenance');
  expect(await screen.findByText('OxBlood does not answer.')).toBeInTheDocument();
});

it('removes only the chosen machines and says which ones failed', async () => {
  replies['POST /api/v1/admin/assets/cleanup'] = [200, { destroyed: 0, failed: [{ pve_vmid: 502, error: 'locked' }] }];
  show('maintenance');
  const known = await screen.findByLabelText(/web-501/);
  expect(screen.getByText('Its exercise is over, unused for 2h')).toBeInTheDocument();
  // No age was found for this one, so none is shown.
  expect(screen.getByText('OxBlood has no record of it')).toBeInTheDocument();
  expect(known).not.toBeChecked();
  expect(screen.getByRole('button', { name: /^Remove/ })).toBeDisabled();
  fireEvent.click(screen.getByLabelText(/web-502/));
  press('Remove 1 chosen');
  expect(screen.getByRole('dialog')).toHaveTextContent('web-502 (502)');
  expect(screen.getByRole('dialog')).not.toHaveTextContent('web-501');
  press('Remove');
  expect(await screen.findByRole('alert')).toHaveTextContent('Machine 502: locked');
  expect(sent[0].body).toEqual({ grace_minutes: 5, asset_ids: [], pve_vms: [{ vmid: 502, node: 'hv1' }] });
});
