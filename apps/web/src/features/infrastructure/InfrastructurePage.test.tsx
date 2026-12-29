import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { InfrastructurePage } from './InfrastructurePage';
import { type Machine, findMachines, gigabytes, sortMachines } from './api';

const GB = 1024 ** 3;
const machine = (vmid: number, name: string, over: Partial<Machine> = {}): Machine => ({ vmid, name, node: 'pve', container: false, status: 'running', cpu: 0.1, cores: 4, memory_used: 2 * GB, memory_total: 4 * GB, used_for: { title: 'Friday cup', drill_id: 7 }, ...over });
const missing = machine(503, 'dc', { status: 'missing', node: null, cpu: null, memory_used: null, memory_total: null, used_for: { title: 'Bank', drill_id: null } });
const full = {
  proxmox: 'connected',
  node: 'pve',
  checked_at: '2026-12-29T08:00:00Z',
  nodes: [{ name: 'pve', online: true, cpu: 0.4, cores: 16, memory_used: 8 * GB, memory_total: 32 * GB }],
  nodes_error: null,
  machines: [machine(501, 'web'), missing, machine(900, 'home-server', { used_for: null, status: 'stopped' })],
  storage: { items: [{ name: 'ssd', holds: ['images'], free: 37 * GB, total: 500 * GB, low: true }, { name: 'nas', holds: ['iso'], free: null, total: null, low: false }], error: null },
  templates: { items: [{ name: 'tpl-web', present: true, needed_by: ['Bank'] }, { name: 'tpl-dc', present: false, needed_by: ['Bank', 'Hospital'] }], error: null },
  networks: { items: [{ name: 'vmbr200', used_by: null, present: true }], conflicts: [] as string[], error: null },
};
const unknown = {
  ...full,
  node: null,
  nodes: [],
  machines: [],
  storage: { items: [], error: 'Not known.' },
  templates: { items: [{ name: 'tpl-web', present: null, needed_by: ['Bank'] }], error: 'Not known.' },
  networks: { items: [{ name: 'vmbr200', used_by: null, present: null }], conflicts: [], error: 'Not known.' },
};

let answers: [number, unknown][];
let asked: number;
/** Each check gets the next answer; the last one repeats. No answers: the check never ends. */
const show = (role: string, ...replies: [number, unknown][]) => {
  answers = replies;
  asked = 0;
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: Request | string) => {
      const url = typeof input === 'string' ? input : input.url;
      const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
      if (url.includes('/api/v1/me')) return json(200, { sub: 'nadia', role });
      if (answers.length === 0) return new Promise<Response>(() => {});
      return json(...answers[Math.min(asked++, answers.length - 1)]);
    }),
  );
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <InfrastructurePage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
};
const row = (name: string) => within(screen.getByText(name).closest('tr') as HTMLElement);

afterEach(() => vi.unstubAllGlobals());

it('claims nothing while Proxmox is being asked', async () => {
  show('admin');
  expect(await screen.findByRole('status', { name: 'Checking Proxmox' })).toBeInTheDocument();
  expect(screen.queryByText(/Connected|None yet|No templates|Missing/)).toBeNull();
});

it('counts the range machines and names the missing ones', async () => {
  show('admin', [200, full]);
  expect(await screen.findByText('1 of 2 running')).toBeInTheDocument();
  expect(screen.getByText('1 missing from Proxmox')).toBeInTheDocument();
  expect(row('dc').getByText('Missing')).toBeInTheDocument();
  expect(row('web').getAllByRole('link', { name: 'Friday cup' })[0]).toHaveAttribute('href', '/exercises?drill=7');
  expect(screen.getByText('24 GB free of 32 GB')).toBeInTheDocument();
  expect(screen.getByText('40% used')).toBeInTheDocument();
});

it('shows free space, and warns when a storage is almost full', async () => {
  show('admin', [200, full]);
  expect(await screen.findByText('37 GB free of 500 GB')).toBeInTheDocument();
  expect(screen.getAllByText('Almost full')).toHaveLength(1);
  expect(screen.getByText('Size not known')).toBeInTheDocument();
});

it('says who needs a missing template, and where an admin makes it', async () => {
  show('admin', [200, full]);
  expect(await screen.findByText('Needed by Bank, Hospital')).toBeInTheDocument();
  expect(screen.getByRole('link', { name: 'Organizations, Manage scenarios' })).toHaveAttribute('href', '/organizations');
});

it('gives operators the same page without other machines or settings links', async () => {
  show('leader', [200, { ...full, machines: full.machines.slice(0, 2) }]);
  expect(await screen.findByText('1 of 2 running')).toBeInTheDocument();
  expect(screen.queryByRole('checkbox')).toBeNull();
  expect(screen.queryByRole('link', { name: /Manage scenarios|settings/i })).toBeNull();
  expect(screen.getByText('Ask an admin to make the missing ones.')).toBeInTheDocument();
});

it('hides other machines until an admin asks for them, and finds them by any word', async () => {
  show('admin', [200, full]);
  expect(await screen.findByText('web')).toBeInTheDocument();
  expect(screen.queryByText('home-server')).toBeNull();
  fireEvent.click(await screen.findByRole('checkbox', { name: 'Show every machine on Proxmox' }));
  expect(screen.getByText('home-server')).toBeInTheDocument();
  fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'off 900' } });
  expect(screen.queryByText('web')).toBeNull();
  expect(screen.getByText('home-server')).toBeInTheDocument();
  expect(screen.getByText('1 of 2 running')).toBeInTheDocument(); // the count never changes meaning
});

it.each([
  ['not_set_up', 'Not set up'],
  ['refused', 'Refused'],
  ['unreachable', 'Not answering'],
])('calls nothing missing when Proxmox is %s', async (proxmox, label) => {
  show('admin', [200, { ...unknown, proxmox }]);
  expect(await screen.findByText(label)).toBeInTheDocument();
  expect(await screen.findByRole('link', { name: 'Open the Proxmox settings' })).toHaveAttribute('href', '/settings?tab=proxmox');
  expect(screen.getAllByText('Not checked')).toHaveLength(2);
  expect(screen.queryByText('Missing')).toBeNull();
  expect(screen.queryByText('None yet')).toBeNull();
});

it('shows a failed part with Retry next to the parts that worked', async () => {
  show('admin', [200, { ...full, templates: { ...unknown.templates, error: 'Proxmox did not answer this check.' } }], [200, full]);
  expect(await screen.findByText('Proxmox did not answer this check.')).toBeInTheDocument();
  expect(screen.getByText('37 GB free of 500 GB')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
  expect(await screen.findByText('Needed by Bank, Hospital')).toBeInTheDocument();
  expect(screen.queryByText('Proxmox did not answer this check.')).toBeNull();
});

it('keeps the last answer when a refresh fails, and says it may be old', async () => {
  show('admin', [200, full], [500, {}]);
  expect(await screen.findByText(/Checked just now/)).toBeInTheDocument();
  fireEvent.click(await screen.findByRole('button', { name: 'Refresh' }));
  expect(await screen.findByText('Could not refresh, so this may be out of date.')).toBeInTheDocument();
  expect(screen.getByText('1 of 2 running')).toBeInTheDocument();
  expect(screen.queryByText(/API error/)).toBeNull();
});

it('warns when scenarios clash over a network', async () => {
  show('admin', [200, { ...full, networks: { ...full.networks, conflicts: ['VLAN 210 is declared by two'] } }]);
  expect(await screen.findByText('VLAN 210 is declared by two')).toBeInTheDocument();
});

it('sorts with unknown values last, both ways', () => {
  const list = [machine(1, 'web10', { cpu: 0.2 }), missing, machine(2, 'web2', { cpu: 0.9 })];
  const names = (key: 'cpu' | 'name', down: boolean) => sortMachines(list, { key, down }).map((m) => m.name);
  expect(names('name', false)).toEqual(['dc', 'web2', 'web10']);
  expect(names('cpu', true)).toEqual(['web2', 'web10', 'dc']);
  expect(names('cpu', false)).toEqual(['web10', 'web2', 'dc']);
  expect(findMachines(list, '').length).toBe(3);
  expect(gigabytes(1.5 * GB)).toBe('1.5 GB');
});
