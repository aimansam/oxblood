import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { ParticipantShell } from '@/components/ParticipantShell';
import { MyMissionPage } from './MyMissionPage';
import type { Mission } from './api';
import { describeMission } from './describe';

const mission = (extra: Partial<Mission> = {}): Mission => ({
  id: 1, title: 'Friday Cup', state: 'live', scenario: 'Bank', scheduled_start_at: null, ended_at: null, duration_limit_minutes: 60, team_play: false,
  side: 'red', next_round: null, clock: { played_seconds: 600, limit_seconds: 3600, running: false }, points: 120, objectives_done: 1, objectives_total: 4,
  guide: ['First step'], vpn: { key: '7-red', problem: null }, accounts: [], positions: [], skills: [], ...extra,
});
const team = { id: 5, name: 'Alpha', color: null, captain_user_id: 2, member_count: 2, match_number: 1, members: [{ user_id: 1, sub: 'ana' }, { user_id: 2, sub: 'cat' }] };

type Answer = [number, unknown];
let answers: Record<string, Answer>;
let client: QueryClient;
let saved: string[];

const show = (open: Mission[], ended: Mission[] = [], extra: Record<string, Answer> = {}) => {
  answers = { '/drills/mine': [200, { open, ended }], '/api/v1/me': [200, { sub: 'ana', role: 'red' }], ...extra };
  vi.stubGlobal('fetch', vi.fn(async (input: Request | string) => {
    const url = typeof input === 'string' ? input : input.url;
    const [status, body] = answers[Object.keys(answers).find((key) => url.includes(key)) ?? ''] ?? [404, { detail: `no answer for ${url}` }];
    return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
  }));
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/mission']}>
        <Routes>
          <Route element={<ParticipantShell />}>
            <Route path="mission" element={<MyMissionPage />} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
};
const fact = (label: string) => within(screen.getByRole('region', { name: 'Mission' })).getByText(label).closest('div');

beforeEach(() => {
  localStorage.clear();
  saved = [];
  URL.createObjectURL = vi.fn(() => 'blob:x');
  URL.revokeObjectURL = vi.fn();
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
    saved.push(this.download);
  });
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it('shows a running exercise with time, points, objectives and the way in', async () => {
  show([mission()]);
  expect(await screen.findByRole('heading', { name: 'Friday Cup' })).toBeInTheDocument();
  expect(fact('Your side')).toHaveTextContent('Red');
  expect(fact('Time left')).toHaveTextContent('50:00');
  expect(fact('Your points')).toHaveTextContent('120');
  expect(fact('Objectives done')).toHaveTextContent('1 of 4');
  expect(screen.getByRole('link', { name: 'Open the map' })).toHaveAttribute('href', '/live/1');
  expect(screen.getByRole('heading', { name: 'Attack guide' })).toBeInTheDocument();
  expect(screen.getByRole('link', { name: 'Change password' })).toHaveAttribute('href', '/change-password');
});

it('shows Blue what to sign in with', async () => {
  show([mission({ side: 'blue', accounts: [{ user: 'look', password: 'Look!2026', use: 'investigation' }] })]);
  const box = await screen.findByRole('region', { name: 'Your sign-ins' });
  expect(box).toHaveTextContent('To read the logs');
  expect(box).toHaveTextContent('look / Look!2026');
  expect(box).not.toHaveTextContent('To make the fixes');
});

it('says so when the mission cannot be loaded, and keeps the last one on screen', async () => {
  const page = show([], [], { '/drills/mine': [500, { detail: 'boom' }] });
  expect(await screen.findByRole('alert')).toHaveTextContent('Your mission could not be loaded. boom');
  expect(screen.queryByText('No mission yet')).toBeNull();
  page.unmount();

  show([mission()]);
  await screen.findByRole('heading', { name: 'Friday Cup' });
  answers['/drills/mine'] = [500, { detail: 'boom' }];
  await client.invalidateQueries({ queryKey: ['my-missions'] });
  expect(await screen.findByRole('alert')).toHaveTextContent('may be out of date');
  expect(screen.getByRole('heading', { name: 'Friday Cup' })).toBeInTheDocument();
});

it('follows the side of the round, not of the account, and asks for the new VPN file', async () => {
  const mine = (side: string, name: string): Answer => [200, { team, side, round: { id: 1, number: 1, name, status: 'active' } }];
  const board: Answer = [200, { frozen: false, clock: null, rounds: [], teams: [], players: [] }];
  const cup = { team_play: true, points: null } as const;
  show([mission(cup)], [], { '/my-team': mine('red', 'Round 1'), '/scoreboard': board, '/openvpn-config': [200, 'client'] });
  fireEvent.click(await screen.findByRole('button', { name: 'VPN file for Red' }));
  expect(await screen.findByText('Downloaded oxblood-red.ovpn.')).toBeInTheDocument();
  expect(saved).toEqual(['oxblood-red.ovpn']);
  expect(screen.queryByText(/download it again/)).toBeNull();

  answers['/drills/mine'] = [200, { open: [mission({ ...cup, side: 'blue', guide: ['Trace it'], vpn: { key: '7-blue', problem: null } })], ended: [] }];
  answers['/my-team'] = mine('blue', 'Round 2');
  await client.invalidateQueries();
  expect(await screen.findByText(/You play Blue now\. The VPN file you downloaded before is for Red/)).toBeInTheDocument();
  expect(screen.getByRole('heading', { name: 'Defense guide' })).toBeInTheDocument();
  expect(within(screen.getByRole('banner')).getByText('blue')).toBeInTheDocument();
  expect(await screen.findByText('Round 2: you play Blue')).toBeInTheDocument();
  expect(screen.getByText('Your captain, cat, submits the answers for Blue.')).toBeInTheDocument();

  answers['/drills/mine'] = [200, { open: [mission({ ...cup, side: 'red', vpn: { key: '8-red', problem: null } })], ended: [] }];
  await client.invalidateQueries();
  expect(await screen.findByText(/The range was rebuilt/)).toBeInTheDocument();
});

it('gives the reason when there is no VPN file', async () => {
  const page = show([mission()], [], { '/openvpn-config': [409, { detail: "This drill's VPN gateway is not running." }] });
  fireEvent.click(await screen.findByRole('button', { name: 'VPN file for Red' }));
  expect(await screen.findByRole('alert')).toHaveTextContent("could not be downloaded. This drill's VPN gateway is not running.");
  expect(saved).toEqual([]);
  page.unmount();

  show([mission({ vpn: { key: '7-red', problem: 'The VPN address is not set.' } })]);
  expect(await screen.findByRole('alert')).toHaveTextContent('The VPN address is not set.');
  expect(screen.getByRole('button', { name: 'VPN file for Red' })).toBeDisabled();
});

it('says when the team or the scoreboard cannot be loaded', async () => {
  show([mission({ team_play: true, points: null })], [], { '/my-team': [500, {}], '/scoreboard': [500, {}] });
  expect(await screen.findByText('Your team could not be loaded.')).toBeInTheDocument();
  expect(await screen.findByText('The scoreboard could not be loaded.')).toBeInTheDocument();
});

it('keeps the result of a finished exercise and lists the others', async () => {
  const over = mission({ state: 'ended', ended_at: '2026-12-28T10:00:00Z', guide: [], vpn: null });
  const page = show([], [over, mission({ id: 2, title: 'November', state: 'ended', points: 40 })]);
  expect(await screen.findByRole('heading', { name: 'Friday Cup' })).toBeInTheDocument();
  expect(screen.getByText(/Thank you for playing/)).toBeInTheDocument();
  expect(fact('Your points')).toHaveTextContent('120');
  expect(screen.queryByRole('link', { name: 'Open the map' })).toBeNull();
  expect(screen.getByRole('region', { name: 'Earlier exercises' })).toHaveTextContent('November');
  page.unmount();

  show([mission({ id: 3, title: 'Tomorrow', state: 'scheduled', clock: null, points: null, guide: [], vpn: null }), mission({ id: 4, title: 'Next month', state: 'scheduled' })], [over]);
  expect(await screen.findByRole('heading', { name: 'Tomorrow' })).toBeInTheDocument();
  expect(screen.getByRole('region', { name: 'Your other exercises' })).toHaveTextContent('Next month');
  expect(screen.getByRole('region', { name: 'Earlier exercises' })).toHaveTextContent('Friday Cup');
});

it('waits for the first exercise without guessing', async () => {
  show([]);
  expect(await screen.findByText('No mission yet')).toBeInTheDocument();
  await waitFor(() => expect(screen.queryByRole('region', { name: 'Mission' })).toBeNull());
});

it('describes every state in its own words', () => {
  const says = (extra: Partial<Mission>) => { const d = describeMission(mission(extra)); return `${d.label}: ${d.detail}`; };
  expect(says({ state: 'scheduled' })).toMatch(/^Scheduled: You are in this exercise/);
  expect(says({ state: 'scheduled', scheduled_start_at: '2027-01-05T09:00:00Z' })).toMatch(/Planned for .*2027/);
  expect(says({ state: 'preparing' })).toMatch(/^Getting ready: The machines are being prepared/);
  expect(says({ state: 'ready' })).toMatch(/^Ready: .*operator starts/);
  expect(says({ state: 'paused' })).toMatch(/^Paused: The exercise is paused/);
  expect(says({ team_play: true, side: null, next_round: { name: 'Round 2', side: 'blue' } })).toBe('Live: Waiting for Round 2. Your team plays Blue.');
  expect(says({})).toMatch(/Connect with your VPN file/);
  expect(says({ vpn: null })).toBe('Live: The exercise is running. Open the map to play.');
  expect(says({ team_play: true, side: null })).toMatch(/No round is running/);
});

it('says what the player leads and has practised, once there is something to say', async () => {
  const positions = [{ side: 'red', name: 'External tester', about: 'Gets in from outside.' }, { side: 'blue', name: 'Log analyst', about: 'Reads the logs.' }];
  const view = show([mission({ positions, skills: [{ label: 'Assessing application vulnerabilities', state: 'team' }] })]);
  const work = within(await screen.findByRole('region', { name: 'Your work' }));
  expect(work.getByRole('heading', { name: 'Your positions' })).toBeInTheDocument();
  expect(work.getByText('Reads the logs.').closest('li')).toHaveTextContent('Blue: Log analyst. Reads the logs.');
  expect(work.getByText('Assessing application vulnerabilities').closest('li')).toHaveTextContent('Shown by your team');
  expect(work.getByRole('link', { name: 'See all my skills' })).toHaveAttribute('href', '/skills');
  view.unmount();
  show([mission()]);
  await screen.findByRole('heading', { name: 'Friday Cup' });
  expect(screen.queryByRole('region', { name: 'Your work' })).toBeNull();
  expect(screen.getByRole('link', { name: 'My skills' })).toHaveAttribute('href', '/skills');
});
