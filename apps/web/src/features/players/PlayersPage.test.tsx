import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { setToken } from '@/api/token';
import { newPasswords } from './newPasswords';
import { PlayersPage } from './PlayersPage';

const drills = [
  { id: 3, title: 'January', status: 'scheduled', max_participants: 10, environment_config: {} },
  { id: 2, title: 'Friday', status: 'active', max_participants: 1, environment_config: {} },
  { id: 1, title: 'November', status: 'completed', max_participants: 10, environment_config: { final_roster: [{ username: 'low', side: 'red', team: null, points: 10 }, { username: 'high', side: 'blue', team: null, points: 90 }] } },
];
const hana = { user_id: 11, username: 'hana', role: 'red', status: 'registered', last_login_at: null };
const made = { name: 'Zara', username: 'zara', password: 'Secret123456', role: 'red', team_id: null, must_change_password: true };

let calls: string[] = [];
const show = (path: string, over: Record<string, [number, unknown]> = {}) => {
  calls = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: Request | string, init?: RequestInit) => {
      const { pathname } = new URL(typeof input === 'string' ? input : input.url, 'http://x');
      const method = typeof input === 'string' ? (init?.method ?? 'GET') : input.method;
      if (method !== 'GET') calls.push(`${method} ${pathname}`);
      const answers: Record<string, [number, unknown]> = {
        '/api/v1/me': [200, { sub: 'x', role: 'leader' }],
        '/api/v2/drills': [200, { drills }],
        '/api/v2/players': [200, { players: [{ id: 11, sub: 'hana', role: 'red', disabled: false, last_login_at: null, exercises: [{ drill_id: 3, title: 'January', status: 'scheduled', side: 'red', team: null }, { drill_id: 1, title: 'November', status: 'completed', side: 'red', team: null }] }] }],
        '/api/v2/players/11/password': [200, { username: 'hana', password: 'Fresh1234567' }],
        ...over,
      };
      const [status, body] = answers[pathname] ?? (/participants$/.test(pathname) ? [200, { participants: [hana] }] : /teams$/.test(pathname) ? [200, { teams: [], match_mode: 'shared' }] : /rounds$/.test(pathname) ? [200, { rounds: [] }] : /candidates$/.test(pathname) ? [200, { candidates: [{ id: 8, sub: 'daniel', role: 'red', temporary: true }] }] : [200, {}]);
      return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
    }),
  );
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[path]}>
        <PlayersPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
};

beforeEach(() => newPasswords.clear());
afterEach(() => vi.unstubAllGlobals());

it('keeps new passwords while another exercise is open, and says they are not saved', async () => {
  show('/players?drill=3');
  await screen.findByText('hana');
  act(() => newPasswords.add(3, [made as never]));
  expect(screen.getByText('Secret123456')).toBeVisible();
  fireEvent.change(screen.getByLabelText('Exercise'), { target: { value: '2' } });
  expect(await screen.findByText(/1 new password for January is not copied/)).toBeInTheDocument();
  expect(screen.queryByText('Secret123456')).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'Show it' }));
  expect(await screen.findByText('Secret123456')).toBeVisible();
});

it('asks before a reload only while passwords are not saved, and forgets them at sign-out', () => {
  const reload = () => !window.dispatchEvent(new Event('beforeunload', { cancelable: true }));
  expect(reload()).toBe(false);
  newPasswords.add(3, [made as never]);
  expect(reload()).toBe(true);
  newPasswords.markSaved(3);
  expect(reload()).toBe(false);
  newPasswords.replace('zara', 'Other1234567'); // the saved list is out of date now
  expect(reload()).toBe(true);
  setToken(null);
  expect(reload()).toBe(false);
  show('/players?drill=3');
  expect(screen.queryByText('Other1234567')).toBeNull();
});

it('does not open another exercise when the address names one that is gone', async () => {
  show('/players?drill=99');
  expect(await screen.findByText('This exercise was not found')).toBeInTheDocument();
  expect(screen.queryByText('hana')).toBeNull();
});

it.each([
  ['participants', 'The players could not be loaded.'],
  ['teams', 'The players could not be loaded.'],
])('says that %s did not load instead of showing an empty exercise', async (what, message) => {
  show('/players?drill=3', { [`/api/v2/drills/3/${what}`]: [503, { detail: 'database is restarting' }] });
  expect(await screen.findByRole('alert')).toHaveTextContent(`${message} database is restarting`);
  expect(screen.queryByRole('button', { name: 'Create teams' })).toBeNull();
  expect(screen.queryByText(/enrolled/)).toBeNull();
});

it('says that the exercises did not load', async () => {
  show('/players?view=exercise', { '/api/v2/drills': [503, { detail: 'database is restarting' }] });
  expect(await screen.findByRole('alert')).toHaveTextContent('The exercises could not be loaded.');
});

it('asks before removing a player, and warns that a running exercise is affected', async () => {
  show('/players?drill=2');
  fireEvent.click(await screen.findByRole('button', { name: 'Remove hana from the exercise' }));
  const dialog = screen.getByRole('dialog', { name: 'Remove hana from this exercise?' });
  expect(dialog).toHaveTextContent('The exercise is running');
  expect(calls).toEqual([]);
  await act(async () => void fireEvent.click(within(dialog).getByRole('button', { name: 'Remove' })));
  expect(calls).toEqual(['DELETE /api/v2/drills/2/participants/11']);
});

it('offers no seats that are not there', async () => {
  show('/players?drill=2');
  fireEvent.click(await screen.findByRole('button', { name: 'Add players' }));
  expect(screen.getByText(/The only seat is taken/)).toBeVisible();
  expect(screen.queryByLabelText('Choose red player')).toBeNull();
});

it('marks accounts that belong to another exercise', async () => {
  show('/players?drill=3');
  expect(await screen.findByRole('option', { name: 'daniel (temporary, from another exercise)' })).toBeInTheDocument();
});

it('shows a finished exercise as finished', async () => {
  show('/players?drill=1');
  expect(await screen.findByText('players took part')).toBeInTheDocument();
  expect(screen.queryByText(/Both sides have players|Start needs/)).toBeNull();
  expect(screen.queryByRole('button', { name: /Remove|New password|Add players/ })).toBeNull();
  const rows = within(screen.getByRole('region', { name: 'Players whose accounts were deleted' })).getAllByRole('row');
  expect(rows.map((r) => r.textContent)).toEqual(['PlayerSidePoints', 'highblue90', 'lowred10']);
});

it('gives a player a new password from the full list, once it is confirmed', async () => {
  show('/players');
  expect(await screen.findByText('1 finished')).toBeInTheDocument();
  expect(screen.getByRole('link', { name: 'November', hidden: true })).toHaveAttribute('href', '/players?drill=1');
  fireEvent.click(screen.getByRole('button', { name: 'New password for hana' }));
  expect(calls).toEqual([]);
  await act(async () => void fireEvent.click(screen.getByRole('button', { name: 'Give a new password' })));
  expect(calls).toEqual(['POST /api/v2/players/11/password']);
  expect(await screen.findByText('Fresh1234567')).toBeVisible();
});
