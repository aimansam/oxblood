import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import type { Drill } from '@/api/types';
import { LiveRangeReact } from './LiveRangeReact';

const topology = {
  drill_id: 1,
  status: 'active',
  scenario: { spec: { spec: { assets: [{ role: 'dmz_gateway', template: 'tpl-debian-base', networks: ['dmz'] }], networks: [{ name: 'dmz', vlan_id: 230, cidr: '10.0.1.0/24' }] } } },
  assets: [{ id: 1, role: 'dmz_gateway', status: 'running' }],
};

afterEach(() => vi.unstubAllGlobals());

it('keeps a half-typed flag when the map finishes loading', async () => {
  let showMap = () => {};
  const mapLoaded = new Promise<void>((resolve) => (showMap = resolve));
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: Request | string) => {
      const isMap = (typeof input === 'string' ? input : input.url).includes('/threat-map');
      if (isMap) await mapLoaded;
      return new Response(JSON.stringify(isMap ? topology : { detail: 'not needed here' }), { status: isMap ? 200 : 404, headers: { 'Content-Type': 'application/json' } });
    }),
  );
  const drill = { id: 1, title: 'Friday drill', status: 'active', drill_type: 'individual', environment_config: { provision_run_id: 1 } } as unknown as Drill;
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <LiveRangeReact drill={drill} user={{ sub: 'red.player', role: 'red' }} />
      </MemoryRouter>
    </QueryClientProvider>,
  );

  expect(screen.getByText('Loading the map')).toBeInTheDocument();
  const box = screen.getByLabelText('Flag');
  fireEvent.change(box, { target: { value: 'FLAG{half' } });
  box.focus();
  await act(async () => showMap());
  expect(await screen.findByText('1/1')).toBeInTheDocument(); // the map has arrived
  expect(screen.queryByText('Loading the map')).not.toBeInTheDocument();

  expect(screen.getByLabelText('Flag')).toBe(box); // the same input, so the cursor stays in it too
  expect(box).toHaveValue('FLAG{half');
  expect(box).toHaveFocus();
  expect(screen.getByRole('button', { name: 'Submit' })).toBeEnabled();
});

const showLiveMapTo = (role: string) => {
  const asked: string[] = [];
  const people = [
    { user_id: 1, username: 'red.one', role: 'red', status: 'registered', last_login_at: '2026-12-28T00:00:00' },
    { user_id: 2, username: 'blue.one', role: 'blue', status: 'registered', last_login_at: null },
    { user_id: 3, username: 'gone.player', role: 'red', status: 'removed', last_login_at: null },
  ];
  const team = { id: 7, name: 'Falcons', color: null, captain_user_id: 1, member_count: 1, match_number: 1, members: [{ user_id: 1, sub: 'red.one' }] };
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: Request | string) => {
      const url = typeof input === 'string' ? input : input.url;
      asked.push(url);
      const body = url.includes('/threat-map') ? topology : url.endsWith('/participants') ? { participants: people } : url.endsWith('/teams') ? { teams: [team], match_mode: 'shared' } : null;
      return new Response(JSON.stringify(body ?? { detail: 'not needed here' }), { status: body ? 200 : 404, headers: { 'Content-Type': 'application/json' } });
    }),
  );
  const drill = { id: 1, title: 'Friday drill', status: 'active', drill_type: 'individual', environment_config: { provision_run_id: 1 } } as unknown as Drill;
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <LiveRangeReact drill={drill} user={{ sub: 'someone', role }} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return asked;
};

it.each(['admin', 'leader'])('lists the players for the %s', async (role) => {
  showLiveMapTo(role);
  const panel = await screen.findByRole('region', { name: 'Players' });
  const red = await within(panel).findByRole('list', { name: 'Red players' });
  expect(red).toHaveTextContent('red.one');
  expect(await within(red).findByText('Falcons')).toBeInTheDocument();
  expect(red).toHaveTextContent(/signed in \S/);
  expect(within(panel).getByRole('list', { name: 'Blue players' })).toHaveTextContent('blue.onenever signed in');
  expect(within(panel).getByText('1 of 2 have signed in')).toBeInTheDocument();
  expect(within(panel).queryByText('gone.player')).not.toBeInTheDocument();
  expect(within(panel).getByRole('link', { name: 'Manage players' })).toHaveAttribute('href', '/players?drill=1');
});

it('does not show or request the player list for a player', async () => {
  const asked = showLiveMapTo('red');
  expect(await screen.findByText('1/1')).toBeInTheDocument();
  expect(screen.queryByRole('region', { name: 'Players' })).not.toBeInTheDocument();
  expect(asked.filter((url) => url.endsWith('/participants'))).toEqual([]);
});

const LIVE = { id: 1, title: 'Friday drill', status: 'active', drill_type: 'individual', duration_limit_minutes: 60, environment_config: { provision_run_id: 1 } };

/** The page as `role` sees it. `answers` maps the end of a path to a body, or to a status code to fail with. */
const open = (role: string, drill: object, answers: Record<string, unknown> = {}) => {
  const calls: string[] = [];
  const all: Record<string, unknown> = { '/threat-map': topology, ...answers };
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: Request | string, init?: RequestInit) => {
      const { pathname } = new URL(typeof input === 'string' ? input : input.url, 'http://x');
      calls.push(`${init?.method ?? (typeof input === 'string' ? 'GET' : input.method)} ${pathname}`);
      const found = Object.entries(all).find(([end]) => pathname.endsWith(end))?.[1] ?? 404;
      const status = typeof found === 'number' ? found : 200;
      return new Response(JSON.stringify(status === 200 ? found : { detail: 'no' }), { status, headers: { 'Content-Type': 'application/json' } });
    }),
  );
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <LiveRangeReact drill={drill as Drill} user={{ sub: 'someone', role }} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return calls;
};

it('asks before stopping', async () => {
  const calls = open('admin', LIVE, { '/stop': { cleanup_status: 'stopped' } });
  fireEvent.click(screen.getByRole('button', { name: 'Stop' }));
  const dialog = screen.getByRole('dialog', { name: 'Stop this exercise?' });
  expect(calls.some((c) => c.endsWith('/stop'))).toBe(false);
  await act(async () => fireEvent.click(within(dialog).getByRole('button', { name: 'Stop exercise' })));
  expect(calls).toContain('POST /api/v2/drills/1/stop');
});

it('says that cancelling a prepared exercise is for good, and why Start would be refused', async () => {
  open('admin', { ...LIVE, status: 'scheduled', scenario_id: 1, environment_config: { provision_run_id: 1, provision_status: 'started' } }, {
    '/range-health': { checks: [{ id: 'mission-roster', label: 'Teams', state: 'needs_attention', required: true, detail: 'Enroll at least one Blue participant.' }] },
  });
  expect(screen.getByRole('status', { name: 'Exercise state' })).toHaveTextContent('Ready');
  expect(await screen.findByText('Enroll at least one Blue participant.')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Cancel exercise' }));
  expect(screen.getByRole('dialog', { name: 'Cancel this exercise for good?' })).toBeInTheDocument();
});

it('offers the cleanup again when machines were left behind', () => {
  open('admin', { ...LIVE, status: 'completed', environment_config: { provision_run_id: 1, cleanup_status: 'failed' } });
  expect(screen.getByRole('button', { name: 'Clean up again' })).toBeInTheDocument();
  expect(screen.getByRole('alert')).toHaveTextContent('could not be removed');
});

it('shows the time played and left', async () => {
  open('admin', LIVE, { '/threat-map': { ...topology, clock: { played_seconds: 600, limit_seconds: 3600, running: false } } });
  expect(await screen.findByText('10:00')).toBeInTheDocument();
  expect(screen.getAllByText(/^50:00/)).not.toHaveLength(0);
});

it('keeps a typed flag through a pause, and ticks off what is done', async () => {
  open('red', { ...LIVE, status: 'paused' }, {
    '/objectives': { side: 'red', objectives: [
      { id: 1, title: 'Get in', points: 100, side: 'red', done: true, flags_captured: 1, flags_total: 1 },
      { id: 2, title: 'Reach both servers', points: 100, side: 'red', done: false, flags_captured: 1, flags_total: 2 },
    ] },
  });
  expect(screen.getByText('The exercise is paused.')).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText('Flag'), { target: { value: 'FLAG{x}' } });
  expect(screen.getByRole('button', { name: 'Submit' })).toBeDisabled();
  expect(await screen.findByText('1 of 2 done')).toBeInTheDocument();
  expect(screen.getByText('(1 of 2 flags)')).toBeInTheDocument();
});

it('tells a player when the objectives could not be loaded', async () => {
  open('red', LIVE, { '/objectives': 503 });
  expect(await screen.findByText(/Your objectives could not be loaded/)).toBeInTheDocument();
});
