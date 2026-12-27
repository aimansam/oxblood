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
  const drill = { id: 1, title: 'Friday drill', status: 'active', drill_type: 'individual' } as unknown as Drill;
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <LiveRangeReact drill={drill} user={{ sub: 'red.player', role: 'red' }} />
      </MemoryRouter>
    </QueryClientProvider>,
  );

  expect(screen.getByText('Loading range graph')).toBeInTheDocument();
  const box = screen.getByLabelText('Flag');
  fireEvent.change(box, { target: { value: 'FLAG{half' } });
  box.focus();
  await act(async () => showMap());
  expect(await screen.findByText('1/1')).toBeInTheDocument(); // the map has arrived
  expect(screen.queryByText('Loading range graph')).not.toBeInTheDocument();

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
  const drill = { id: 1, title: 'Friday drill', status: 'active', drill_type: 'individual' } as unknown as Drill;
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
  expect(within(red).getByText('signed in')).toBeInTheDocument();
  expect(within(panel).getByRole('list', { name: 'Blue players' })).toHaveTextContent('blue.onenot signed in');
  expect(within(panel).getByText('1 of 2 signed in')).toBeInTheDocument();
  expect(within(panel).queryByText('gone.player')).not.toBeInTheDocument();
  expect(within(panel).getByRole('link', { name: 'Manage players' })).toHaveAttribute('href', '/players?drill=1');
});

it('does not show or request the player list for a player', async () => {
  const asked = showLiveMapTo('red');
  expect(await screen.findByText('1/1')).toBeInTheDocument();
  expect(screen.queryByRole('region', { name: 'Players' })).not.toBeInTheDocument();
  expect(asked.filter((url) => url.endsWith('/participants'))).toEqual([]);
});
