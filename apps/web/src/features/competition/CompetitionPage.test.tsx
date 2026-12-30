import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { Toaster } from 'sonner';
import { afterEach, expect, it, vi } from 'vitest';
import { CompetitionPage } from './CompetitionPage';
import { flagTrouble } from './RoundsTab';

const drill = (id: number, title: string, status: string, drill_type = 'team', environment_config = {}) => ({ id, title, status, drill_type, max_participants: 10, environment_config });
const drills = [drill(5, 'Plain', 'scheduled', 'individual'), drill(4, 'Next cup', 'scheduled'), drill(3, 'Live cup', 'active', 'team', { provision_run_id: 9 }), drill(2, 'Old cup', 'completed'), drill(1, 'Gone', 'cancelled')];
const team = (id: number, name: string, member_count = 1) => ({ id, name, color: null, position: id, match_number: 1, member_count, members: [] });
const sides = { 1: { side: 'red' }, 2: { side: 'blue' } };
const round = (number: number, status: string, over = {}) => ({ id: number, number, name: `Round ${number}`, status, assignments: sides, started_at: null, ended_at: null, freeze_at: null, ...over });
const running = round(1, 'active', { played_seconds: 65, clock_running: false });
const row = (team_id: number, name: string, over = {}) => ({ team_id, name, color: null, rank: 1, total: 0, members: 1, by_round: {}, last_scored_at: null, ...over });
const event = (id: number, over = {}) => ({ id, round_id: 1, team_id: 1, player: null, kind: 'award', points: 30, reason: `reason ${id}`, created_by: 'nadia', created_at: '2026-12-29T08:00:00Z', undone: false, can_undo: true, ...over });

let calls: string[] = [];
type Answers = Record<string, [number, unknown]>;
const show = (path: string, over: Answers = {}) => {
  calls = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: Request | string, init?: RequestInit) => {
      const { pathname } = new URL(typeof input === 'string' ? input : input.url, 'http://x');
      const method = typeof input === 'string' ? (init?.method ?? 'GET') : input.method;
      if (method !== 'GET') calls.push(`${method} ${pathname} ${typeof input === 'string' ? (init?.body ?? '') : ''}`.replace(/( \{\})? *$/, ''));
      const last = pathname.split('/').pop() as string;
      const answers: Answers = {
        '/api/v2/drills': [200, { drills }],
        teams: [200, { teams: [team(1, 'Alpha'), team(2, 'Bravo', 0)], match_mode: 'shared' }],
        rounds: [200, { rounds: [running, round(2, 'pending')], range_reset: null, flag_rotation: null }],
        scoreboard: [200, { frozen: false, rounds: [running, round(2, 'pending')], teams: [row(1, 'Alpha', { total: 40, by_round: { 1: 30, none: 10 }, last_scored_at: '2026-12-29T08:00:00Z' }), row(2, 'Bravo', { rank: 2 })], players: [] }],
        'score-events': [200, { events: [event(8), event(7, { kind: 'flag', can_undo: false, player: 'ana', reason: 'Captured red-web' }), event(6, { undone: true, can_undo: false })], total: 340 }],
        ...over,
      };
      const [status, body] = answers[`${method} ${last}`] ?? answers[pathname] ?? answers[last] ?? [200, {}];
      return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
    }),
  );
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Toaster />
      <MemoryRouter initialEntries={[path]}>
        <CompetitionPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
};

afterEach(() => vi.unstubAllGlobals());

it('opens the competition that runs, not the newest exercise, and never another than the address names', async () => {
  const page = show('/competition');
  expect(await screen.findByText('Round 1')).toBeInTheDocument();
  expect(screen.getByLabelText('Exercise')).toHaveValue('3');
  expect(screen.queryByRole('option', { name: /Gone/ })).toBeNull();
  page.unmount();
  show('/competition?drill=99');
  expect(await screen.findByText('This exercise was not found')).toBeInTheDocument();
  expect(screen.queryByText('Round 1')).toBeNull();
});

it.each([
  ['/api/v2/drills', 'rounds', 'The exercises could not be loaded.'],
  ['teams', 'rounds', 'The teams could not be loaded.'],
  ['rounds', 'rounds', 'The rounds could not be loaded.'],
  ['scoreboard', 'referee', 'The scoreboard could not be loaded.'],
  ['score-events', 'referee', 'The score changes could not be loaded.'],
])('says so when %s fails, instead of looking empty', async (what, tab, message) => {
  show(`/competition?drill=3&tab=${tab}`, { [what]: [500, {}] });
  expect(await screen.findByText(message)).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /Plan/ })).toBeNull();
  expect(screen.queryByText(/No (exercises|teams|score changes) yet/)).toBeNull();
});

it('sends an exercise without teams to the Players page while teams can still be made', async () => {
  const page = show('/competition?drill=5', { teams: [200, { teams: [] }] });
  expect(await screen.findByRole('link', { name: 'Create teams' })).toHaveAttribute('href', '/players?drill=5');
  page.unmount();
  show('/competition?drill=2', { teams: [200, { teams: [] }] });
  expect(await screen.findByText('This exercise has no teams')).toBeInTheDocument();
  expect(screen.queryByRole('link', { name: 'Create teams' })).toBeNull();
});

it('asks before finishing a round, and shows its clock and the teams without players', async () => {
  show('/competition?drill=3');
  expect(await screen.findByLabelText('Round time')).toHaveTextContent('01:05');
  expect(screen.getByText(/Bravo has no players/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Finish round' }));
  expect(calls).toEqual([]);
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Finish round' }));
  await waitFor(() => expect(calls).toEqual(['POST /api/v2/drills/3/rounds/1/finish']));
});

it('asks before a reset, which is only there between rounds', async () => {
  const page = show('/competition?drill=3');
  expect(await screen.findByRole('button', { name: 'Reset range' })).toBeDisabled();
  page.unmount();
  show('/competition?drill=3', { rounds: [200, { rounds: [round(1, 'finished', { played_seconds: 60 }), round(2, 'pending')], range_reset: { status: 'failed', error: 'The server restarted before the reset finished.', at: '2026-12-29T08:00:00Z' } }] });
  expect(await screen.findByText(/The last reset failed: The server restarted before the reset finished\. Reset again/)).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: 'Start round' })).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'Reset range' }));
  expect(calls).toEqual([]);
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Reset range' }));
  await waitFor(() => expect(calls).toEqual(['POST /api/v2/drills/3/range/reset']));
});

it('offers no round controls before the start or after the end', async () => {
  const page = show('/competition?drill=4', { rounds: [200, { rounds: [round(1, 'pending'), round(2, 'pending')] }] });
  expect(await screen.findByText(/Round 1 can start once the exercise is running/)).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: 'Start round' })).toBeNull();
  fireEvent.change(screen.getByLabelText('Number of rounds'), { target: { value: '4' } });
  await waitFor(() => expect(calls).toEqual(['POST /api/v2/drills/4/rounds/plan {"rounds":4}']));
  page.unmount();
  show('/competition?drill=2', { rounds: [200, { rounds: [round(1, 'finished', { played_seconds: 60 }), round(2, 'pending')] }] });
  expect(await screen.findByText('Not played')).toBeInTheDocument();
  expect(screen.queryAllByRole('button').map((b) => b.textContent)).toEqual([]);
});

it('says that players see a frozen scoreboard, on both tabs', async () => {
  const frozen = [200, { frozen: false, teams: [row(1, 'Alpha')], players: [], rounds: [{ ...running, freeze_at: '2026-12-29T00:00:00Z' }] }] as [number, unknown];
  const over = { rounds: frozen, scoreboard: frozen };
  vi.useFakeTimers({ now: new Date('2026-12-29T09:00:00Z'), toFake: ['Date'] });
  try {
    const page = show('/competition?drill=3', over);
    expect(await screen.findByText(/Scoreboard frozen: players see the points of/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Unfreeze' }));
    await waitFor(() => expect(calls[0]).toContain('"freeze_at":null'));
    page.unmount();
    show('/competition?drill=3&tab=referee', over);
    expect(await screen.findByText(/Frozen for players since/)).toBeInTheDocument();
  } finally {
    vi.useRealTimers();
  }
});

it('does not call planting a success when it failed', async () => {
  const rotation = { round: 1, status: 'failed', rotated: [], failed: [{ flag: 'red-web', error: 'x' }], lost: ['red-web'] };
  show('/competition?drill=3', { 'rotate-flags': [200, rotation] });
  fireEvent.click(await screen.findByRole('button', { name: 'Re-plant flags' }));
  expect(await screen.findByText(/Nobody can score red-web until it is planted again/)).toBeInTheDocument();
  expect(screen.queryByText('Flags planted again')).toBeNull();
});

it('explains which flags still count', () => {
  const failed = [{ flag: 'a', error: '' }, { flag: 'b', error: '' }];
  expect(flagTrouble({ round: 1, status: 'rotated', rotated: ['a'], failed: [] })).toBeNull();
  expect(flagTrouble({ round: 1, status: 'partial', rotated: [], failed, lost: ['b'] })).toBe('Nobody can score b until it is planted again. Still scored with the old value: a.');
  expect(flagTrouble({ round: 1, status: 'failed', rotated: [], failed: [] })).toBe('The new flags could not be put on the machines.');
});

it('shows points from outside the rounds, and no place for a team without points', async () => {
  show('/competition?drill=3&tab=referee');
  expect(await screen.findByRole('columnheader', { name: 'Other' })).toBeInTheDocument();
  const cells = (name: RegExp) => within(screen.getByRole('row', { name })).getAllByRole('cell').map((c) => c.textContent);
  expect(cells(/Alpha/)).toEqual(['1', 'Alpha1 playerR1 30 · R2 0 · Other 10', '30', '0', '10', '40']);
  expect(cells(/Bravo/)[0]).toBe('–');
});

it('names the round and player in the ledger, undoes a mistake, and can show all of it', async () => {
  show('/competition?drill=3&tab=referee');
  const flag = (await screen.findByText('Captured red-web')).closest('li') as HTMLElement;
  expect(flag).toHaveTextContent('Alpha · Flag · ana');
  expect(flag).toHaveTextContent('Round 1 · by nadia');
  expect(within(flag).queryByRole('button')).toBeNull();
  expect(screen.getByText(/The latest 3 of 340 changes/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Undo reason 8 for Alpha' }));
  await waitFor(() => expect(calls).toEqual(['POST /api/v2/drills/3/score-events/8/undo']));
  fireEvent.click(screen.getByRole('button', { name: 'Show all' }));
  await waitFor(() => expect(vi.mocked(fetch).mock.calls.some(([url]) => String(url).includes('limit=10000'))).toBe(true));
});

it('refuses impossible points, and forgets the form when another exercise is opened', async () => {
  show('/competition?drill=3&tab=referee');
  fireEvent.change(await screen.findByLabelText('Team'), { target: { value: '1' } });
  fireEvent.change(screen.getByLabelText('Reason'), { target: { value: 'good report' } });
  const points = screen.getByLabelText('Points');
  fireEvent.change(points, { target: { value: '-5' } });
  expect(screen.getByRole('alert')).toHaveTextContent('To take points away, choose Penalty.');
  fireEvent.change(points, { target: { value: '3000000000' } });
  expect(screen.getByRole('alert')).toHaveTextContent('from 1 to 10,000');
  expect(screen.getByRole('button', { name: 'Record' })).toBeDisabled();
  fireEvent.change(points, { target: { value: '30' } });
  expect(screen.getByRole('button', { name: 'Record' })).toBeEnabled();
  fireEvent.change(screen.getByLabelText('Exercise'), { target: { value: '2' } });
  await waitFor(() => expect(screen.getByLabelText('Exercise')).toHaveValue('2'));
  expect(await screen.findByLabelText('Reason')).toHaveValue('');
  expect(screen.getByRole('button', { name: 'Record' })).toBeDisabled();
});

it('says when Blue can start fixing, and lets the operator open it early', async () => {
  const opening = (open: boolean) => [200, { applies: true, open, opens_at: '2026-12-29T08:30:00Z' }] as [number, unknown];
  const page = show('/competition?drill=3', { opening: opening(false), open: [200, {}] });
  const box = await screen.findByRole('region', { name: 'Blue fixing' });
  expect(box).toHaveTextContent(/opens at/);
  fireEvent.click(within(box).getByRole('button', { name: 'Open fixing now' }));
  await waitFor(() => expect(calls).toEqual(['POST /api/v2/drills/3/fixes/open']));
  page.unmount();
  const again = show('/competition?drill=3', { opening: opening(true) });
  expect(await screen.findByRole('region', { name: 'Blue fixing' })).toHaveTextContent('is open.');
  expect(screen.queryByRole('button', { name: 'Open fixing now' })).toBeNull();
  again.unmount();
  show('/competition?drill=3', { opening: [200, { applies: false, open: false, opens_at: null }] });
  await screen.findByText('Round 1');
  expect(screen.queryByRole('region', { name: 'Blue fixing' })).toBeNull();
});

it('offers the reports of an exercise without teams, when its scenario has Blue work', async () => {
  const plain = (env: object) => ({ teams: [200, { teams: [] }], reports: [200, []], '/api/v2/drills': [200, { drills: [drill(5, 'Plain', 'active', 'individual', env)] }] }) as Answers;
  const page = show('/competition?drill=5', plain({ blue_report: { enabled: true } }));
  expect(await screen.findByText('This exercise has no teams')).toBeInTheDocument();
  expect(await screen.findByText(/report is on|incident report/i)).toBeInTheDocument();
  page.unmount();
  show('/competition?drill=5', plain({}));
  expect(await screen.findByText('This exercise has no teams')).toBeInTheDocument();
  expect(screen.queryByText(/incident report/i)).toBeNull();
});
