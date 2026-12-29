import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { ScoreboardPage } from './ScoreboardPage';
import { ScoreboardScreen } from './ScoreboardScreen';

const drill = (id: number, title: string, status: string, drill_type = 'team') => ({ id, title, status, drill_type, max_participants: 10, environment_config: {}, actual_end_at: null });
const drills = [drill(5, 'Next month', 'scheduled'), { ...drill(4, 'Plain', 'completed', 'individual'), actual_start_at: '2026-12-29T07:00:00Z' }, drill(3, 'Live cup', 'active'), drill(1, 'Gone', 'cancelled')];
const FREEZE = '2026-12-29T08:00:00Z';
const round = (over = {}) => ({ id: 1, number: 1, name: 'Round 1', status: 'active', assignments: {}, freeze_at: null, played_seconds: 65, clock_running: false, ...over });
const clock = { played_seconds: 600, limit_seconds: 3600, running: false };
const board = (total: number, over = {}) => ({
  frozen: false,
  clock,
  rounds: [round()],
  teams: [
    { team_id: 1, name: 'Alpha', color: '#e5484d', rank: 1, total, members: 2, by_round: { 1: total }, last_scored_at: FREEZE },
    { team_id: 2, name: 'Bravo', color: null, rank: 2, total: 0, members: 1, by_round: {}, last_scored_at: null },
  ],
  players: [{ user_id: 7, name: 'ana', team_id: 1, total: 20 }],
  ...over,
});
const frozen = (at = FREEZE) => board(160, { frozen: true, rounds: [round({ freeze_at: at })] });
const entry = (user_id: number, username: string, side: string, total_points: number, rank: number) => ({ user_id, username, side, total_points, rank, flags_captured: total_points ? 1 : 0 });

type Answers = Record<string, [number, unknown]>;
let answers: Answers = {};
let asked: string[] = [];
let client: QueryClient;
const show = (path: string, over: Answers = {}) => {
  asked = [];
  answers = {
    '/api/v2/drills': [200, { drills }],
    rounds: [200, { rounds: [round()] }],
    'as-player': [200, board(160)],
    scoreboard: [200, board(285)],
    '/api/v2/leaderboard/drill/4': [200, { leaderboard: [entry(1, 'ana', 'red', 100, 1), entry(2, 'ben', 'blue', 25, 2), entry(3, 'cat', 'red', 0, 3)], count: 3 }],
    ...over,
  };
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: Request | string) => {
      const url = new URL(typeof input === 'string' ? input : input.url, 'http://x');
      asked.push(url.pathname + url.search);
      const last = url.pathname.split('/').pop() as string;
      const [status, body] = (url.searchParams.has('as_player') ? answers['as-player'] : undefined) ?? answers[url.pathname] ?? answers[last] ?? [200, {}];
      return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
    }),
  );
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>{path.includes('/screen') ? <ScoreboardScreen /> : <ScoreboardPage />}</MemoryRouter>
    </QueryClientProvider>,
  );
};
const total = async (team: string) => within(await screen.findByRole('row', { name: new RegExp(team) })).getAllByRole('cell').at(-1)?.textContent;

afterEach(() => vi.unstubAllGlobals());

it('opens the exercise that runs, with its round, and never another than the address names', async () => {
  const page = show('/scoreboard');
  expect(await total('Alpha')).toBe('160');
  expect(screen.getByLabelText('Exercise')).toHaveValue('3');
  expect(screen.queryByRole('option', { name: /Gone/ })).toBeNull();
  expect(screen.getByRole('option', { name: 'Plain #4 · completed' })).toBeInTheDocument();
  const status = screen.getByRole('group', { name: 'Exercise status' });
  await waitFor(() => expect(status).toHaveTextContent('LiveRound 1 of 1 · 01:0510:00 played of 1:00:00'));
  expect(screen.getByRole('link', { name: 'Live range' })).toHaveAttribute('href', '/live/3');
  expect(screen.getByText('Top players').closest('details')).toHaveAttribute('open');
  page.unmount();

  show('/scoreboard?drill=99');
  expect(await screen.findByText('This exercise was not found')).toBeInTheDocument();
  expect(screen.getByLabelText('Exercise')).toHaveValue('');
  expect(screen.queryByText(/No scores/)).toBeNull();
});

it('hides live points during a freeze until a referee asks, and again at the next freeze', async () => {
  show('/scoreboard?drill=3', { 'as-player': [200, frozen()] });
  expect(await total('Alpha')).toBe('160');
  expect(asked.filter((a) => a.includes('/scoreboard')).every((a) => a.includes('as_player=true'))).toBe(true);

  fireEvent.click(screen.getByRole('button', { name: 'Show live points' }));
  expect(await screen.findByText('These are the live points.')).toBeInTheDocument();
  expect(await total('Alpha')).toBe('285');

  answers['as-player'] = [200, frozen('2026-12-29T09:00:00Z')];
  await client.invalidateQueries();
  await waitFor(() => expect(screen.queryByText('These are the live points.')).toBeNull());
  expect(await total('Alpha')).toBe('160');
});

it('never shows live points on the big screen', async () => {
  show('/scoreboard/screen?drill=3', { 'as-player': [200, frozen()] });
  const [alpha, bravo] = within(await screen.findByRole('list', { name: 'Standings' })).getAllByRole('listitem');
  expect(alpha).toHaveTextContent('1Alpha 2 players160');
  expect(bravo).toHaveTextContent('–Bravo 1 player0');
  expect(screen.getByText(/The scoreboard is frozen/)).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /live points/ })).toBeNull();
  expect(asked.some((a) => a.endsWith('/scoreboard'))).toBe(false);
});

it('shows both sides and everyone who plays in plain Red against Blue', async () => {
  const plain = { 'as-player': [200, board(0, { teams: [], rounds: [], players: [] })] } as Answers;
  const page = show('/scoreboard?drill=4', plain);
  expect(await screen.findByRole('group', { name: 'Red side' })).toHaveTextContent('Red 2 players100');
  expect(screen.getByRole('group', { name: 'Blue side' })).toHaveTextContent('Blue 1 player25');
  expect(screen.getByRole('row', { name: /cat/ })).toHaveTextContent('–catRed00');
  expect(screen.getByRole('group', { name: 'Exercise status' })).toHaveTextContent('CompletedFinal resultplayed 10 min');
  expect(screen.getByRole('link', { name: 'Report' })).toHaveAttribute('href', '/reports/4');
  page.unmount();

  show('/scoreboard?drill=4', { ...plain, '/api/v2/leaderboard/drill/4': [200, { leaderboard: [], count: 0 }] });
  expect(await screen.findByText('Nobody took part in this exercise')).toBeInTheDocument();
});

it.each([
  ['/scoreboard', '/api/v2/drills', 'The exercises could not be loaded.'],
  ['/scoreboard?drill=3', 'as-player', 'The scoreboard could not be loaded.'],
  ['/scoreboard/screen?drill=3', 'as-player', 'The scoreboard could not be loaded.'],
])('%s says so when %s fails, instead of looking empty', async (path, what, message) => {
  show(path, { [what]: [500, {}] });
  expect(await screen.findByText(message)).toBeInTheDocument();
  expect(screen.getByRole('heading', { level: 1 })).toBeInTheDocument();
  expect(screen.queryByText(/^No /)).toBeNull();
});

it('keeps the last points when a refresh fails, and says they may be old', async () => {
  show('/scoreboard?drill=4', { 'as-player': [200, board(0, { teams: [], rounds: [], players: [] })] });
  expect(await total('ana')).toBe('100');
  answers['/api/v2/leaderboard/drill/4'] = [500, {}];
  await client.invalidateQueries();
  expect(await screen.findByText('Could not refresh, so these points may be out of date.')).toBeInTheDocument();
  expect(await total('ana')).toBe('100');
});

it('has no report to link to when the exercise was never played', async () => {
  show('/scoreboard?drill=4', { '/api/v2/drills': [200, { drills: [{ ...drill(4, 'Plain', 'completed', 'individual'), actual_start_at: null }] }] });
  expect(await screen.findByRole('link', { name: 'Big screen' })).toBeInTheDocument();
  expect(screen.queryByRole('link', { name: 'Report' })).not.toBeInTheDocument();
});
