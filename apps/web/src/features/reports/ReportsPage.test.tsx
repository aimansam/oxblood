import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { ReportDetail } from './ReportDetail';
import { ReportsPage } from './ReportsPage';

const won = { kind: 'team', winner: 'Alpha', points: 92, second: 'Bravo', second_points: 50 };
const row = (id: number, title: string, over = {}) => ({ id, title, status: 'completed', type: 'team', organization: 'Bank Harimau', started_at: '2026-12-29T08:00:00Z', ended_at: '2026-12-29T09:30:00Z', players: 8, result: won, ...over });
const player = (user: string, over = {}) => ({ rank: null, user, team: 'Alpha', side: null, points: 0, flags: 0, first_bloods: 0, wrong_attempts: 0, accuracy: null, submitted_anything: false, ...over });
const moment = (text: string, over = {}) => ({ at: '2026-12-29T08:12:00Z', played_s: 720, kind: 'round', text, detail: null, who: null, team: null, side: null, points: null, first: false, ...over });
const team = (team_id: number, name: string, total: number) => ({ team_id, name, color: null, rank: team_id, total, members: 4, by_round: { 1: total }, last_scored_at: '2026-12-29T08:12:00Z' });
const card = (team_id: number, name: string, red_points: number) => ({ team_id, name, red_points, blue_points: 7, flags: 1, first_bloods: 1, detections: 0, penalties: 0, wrong_attempts: 6, accuracy: 0.14, median_capture_s: 720 });
const report = (over = {}, drill = {}) => ({
  drill: { id: 5, title: 'National Cup', status: 'completed', type: 'team', organization: 'Bank Harimau', started_at: '2026-12-29T08:00:00Z', ended_at: '2026-12-29T09:30:00Z', duration_s: 3000, paused_s: 2400, planned_minutes: 120, ...drill },
  result: won,
  board: { frozen: false, clock: null, rounds: [{ id: 1, number: 1, name: 'Round 1', status: 'finished' }], teams: [team(1, 'Alpha', 92), team(2, 'Bravo', 50)], players: [] },
  sides: null,
  team_scorecards: [card(1, 'Alpha', 85), card(2, 'Bravo', 0)],
  players: [player('ana', { points: 85, flags: 1, first_bloods: 1, wrong_attempts: 6, accuracy: 0.14, submitted_anything: true }), player('=cmd')],
  rounds: [{ number: 1, name: 'Round 1', status: 'finished', teams: [], flags: [], never_captured: [] }],
  flags: [
    { flag_id: 1, name: 'red-user', side: 'red', points: 100, captures: [{ who: 'ana', team: 'Alpha', round: 1, after_s: 720, first: true }] },
    { flag_id: 2, name: 'backup', side: null, points: 50, captures: [] },
  ],
  moments: [moment('Round 1 started'), moment('Captured red-user', { kind: 'flag', who: 'ana', team: 'Alpha', side: 'red', points: 85, first: true }), moment('Penalty: Late', { kind: 'referee', who: 'nadia', team: 'Bravo', points: -5 })],
  referee_actions: { penalty: 1 },
  range_resets: 0,
  objectives: {},
  observations: ['Nobody captured backup.'],
  ...over,
});

let asked: string[] = [];
let client: QueryClient;
const show = (path: string, answer: [number, unknown] | (() => [number, unknown])) => {
  asked = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: Request | string) => {
      asked.push(new URL(typeof input === 'string' ? input : input.url, 'http://x').pathname);
      const [status, body] = typeof answer === 'function' ? answer() : answer;
      return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
    }),
  );
  client = new QueryClient({ defaultOptions: { queries: { retry: false, retryDelay: 1 } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/reports" element={<ReportsPage />} />
          <Route path="/reports/:id" element={<ReportDetail />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
};
const section = (name: string) => within(screen.getByRole('region', { name }));

afterEach(() => {
  client.clear();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it('lists who won each exercise, and searches', async () => {
  show('/reports', [200, { reports: [row(5, 'National Cup'), row(4, 'Quiet one', { result: null, type: 'individual', players: 1 })] }]);
  const cup = await screen.findByRole('link', { name: /National Cup/ });
  expect(cup).toHaveTextContent(/Bank Harimau · Team competition · 8 players/);
  expect(cup).toHaveTextContent(/Alpha won.*92 to 50 points/);
  expect(screen.getByRole('link', { name: /Quiet one/ })).toHaveTextContent(/1 player · .*Nobody scored/);
  fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'alpha' } });
  expect(screen.queryByRole('link', { name: /Quiet one/ })).not.toBeInTheDocument();
  fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'zzz' } });
  expect(screen.getByText('No report matches your search')).toBeInTheDocument();
});

it('a list that fails does not claim there are no exercises', async () => {
  let ok = false;
  show('/reports', () => (ok ? [200, { reports: [] }] : [500, {}]));
  expect(await screen.findByRole('alert')).toHaveTextContent('The reports could not be loaded.');
  expect(screen.queryByText('No finished exercises yet')).not.toBeInTheDocument();
  ok = true;
  fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
  expect(await screen.findByText('No finished exercises yet')).toBeInTheDocument();
});

it('shows a competition: result, teams, players, flags and who did what', async () => {
  show('/reports/5', [200, report()]);
  expect(await screen.findByText('Alpha won with 92 points, 42 ahead of Bravo.')).toBeInTheDocument();
  expect(document.title).toBe('National Cup report');
  expect(screen.getByText('50 min')).toBeInTheDocument();
  expect(screen.getByText('2 h 00 min planned, paused for 40 min')).toBeInTheDocument();
  expect(screen.getByText('1 of 2')).toBeInTheDocument();
  expect(screen.getByText('1 operator change')).toBeInTheDocument();
  expect(section('Result').getAllByRole('row', { name: /Alpha/ })[1]).toHaveTextContent('Alpha85711614%12 min');
  expect(section('Players').getByRole('row', { name: /ana/ })).toHaveTextContent('anaAlpha8511614%');
  expect(section('Flags').getByRole('row', { name: /red-user/ })).toHaveTextContent('ana, Alpha round 1, after 12 min, first');
  expect(section('Flags').getByRole('row', { name: /backup/ })).toHaveTextContent('Nobody');
  const moments = section('Key moments').getAllByRole('listitem');
  expect(moments[1]).toHaveTextContent(/Captured red-user.*ana, Alpha · first to capture it\+85/);
  expect(moments[2]).toHaveTextContent(/Penalty: Late.*for Bravo, by nadia-5/);
  expect(asked).toEqual(['/api/v2/drills/5/quality']);
});

it('shows plain Red against Blue with sides and ranks', async () => {
  const sides = [{ side: 'red', players: 1, points: 85 }, { side: 'blue', players: 1, points: 0 }];
  const everyone = [player('ana', { rank: 1, team: null, side: 'red', points: 85, flags: 1 }), player('ben', { rank: 2, team: null, side: 'blue' })];
  show('/reports/5', [200, report({ board: null, sides, players: everyone, team_scorecards: [], rounds: [], result: { ...won, kind: 'side', winner: 'red', second: 'blue', second_points: 0 } })]);
  expect(await screen.findByText('Red won with 92 points, 92 ahead of Blue.')).toBeInTheDocument();
  expect(screen.getByRole('group', { name: 'Red side' })).toHaveTextContent('85');
  expect(section('Players').getByRole('row', { name: /ana/ })).toHaveTextContent('1anaRed');
  expect(section('Players').getByRole('row', { name: /ben/ })).toHaveTextContent('–benBlue');
});

it('prints, and downloads the results without running a pasted formula', async () => {
  const print = vi.fn();
  vi.stubGlobal('print', print);
  let file: Blob | undefined;
  vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: (b: Blob) => ((file = b), 'blob:x'), revokeObjectURL: vi.fn() }));
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined);
  show('/reports/5', [200, report()]);
  fireEvent.click(await screen.findByRole('button', { name: 'Print or save as PDF' }));
  expect(print).toHaveBeenCalledOnce();
  fireEvent.click(screen.getByRole('button', { name: 'Results (CSV)' }));
  const reader = new FileReader();
  reader.readAsText(file as Blob);
  await waitFor(() => expect(reader.result).not.toBeNull());
  const lines = String(reader.result).replace('\ufeff', '').split('\n');
  expect(lines).toEqual(['place,player,side,team,team place,team points,points,flags,first captures,wrong guesses,accuracy %', ',ana,,Alpha,1,92,85,1,1,6,14', ",'=cmd,,Alpha,1,92,0,0,0,0,"]);
});

it.each([
  ['active', 'This exercise is still running', 'Live range'],
  ['scheduled', 'This exercise has not started yet', 'Exercises'],
  ['cancelled', 'This exercise was cancelled before it started', null],
])('an exercise that is %s has no report yet, and shows no points', async (status, title, link) => {
  show('/reports/5', [200, report({}, { status, started_at: status === 'active' ? '2026-12-29T08:00:00Z' : null })]);
  expect(await screen.findByText(title)).toBeInTheDocument();
  expect(screen.getByRole('heading', { name: 'National Cup', level: 1 })).toBeInTheDocument();
  expect(document.body.textContent).not.toMatch(/92|85/);
  expect(screen.queryByRole('button', { name: /Print/ })).not.toBeInTheDocument();
  if (link) expect(screen.getByRole('link', { name: link })).toBeInTheDocument();
});

it('a report that cannot be shown keeps a title and the way back', async () => {
  show('/reports/99', [404, { detail: 'Drill not found' }]);
  expect(await screen.findByText('This report was not found')).toBeInTheDocument();
  expect(screen.getByRole('link', { name: 'Reports' })).toHaveAttribute('href', '/reports');
  expect(asked).toHaveLength(1);
});

it('a report that fails says so and can be tried again, without calling it empty', async () => {
  let ok = false;
  show('/reports/5', () => (ok ? [200, report()] : [500, {}]));
  await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('The report could not be loaded.'));
  expect(screen.queryByText(/Nobody|Nothing/)).not.toBeInTheDocument();
  ok = true;
  fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
  expect(await screen.findByRole('heading', { name: 'National Cup', level: 1 })).toBeInTheDocument();
});

const cell = (user: string, over = {}) => ({ user_id: 1, user, team: 'Alpha', positions: ['External tester'], skills: { S0656: 'shown', S0532: 'open', T1118: 'shown' }, next: [{ side: 'red', position: 'Internal tester', reason: 'Not tried yet.' }], ...over });
const skills = (over = {}) => ({
  version: '2.2.0',
  trained: [{ code: 'S0656', label: 'Assessing application vulnerabilities', kind: 'skill' }, { code: 'S0532', label: 'Analyzing software configurations', kind: 'skill' }, { code: 'T1118', label: 'Identify vulnerabilities', kind: 'task' }],
  players: [cell('ana'), cell('gone', { user_id: null, skills: {}, next: [] })],
  missing: ['Analyzing software configurations'],
  captures: [{ flag_id: 1, flag: 'red-user', round_id: 6, round: 1, team_id: 3, team: 'Alpha', set_by: null, members: [{ user_id: 1, name: 'ana', ticked: true }, { user_id: 2, name: 'ben', ticked: false }] }],
  ...over,
});

it('lists the skills of every player, what nobody showed, and what to try next', async () => {
  show('/reports/5', [200, report({ skills: skills() })]);
  await screen.findByRole('region', { name: 'Skills' });
  const part = section('Skills');
  expect(part.getByText(/Nobody showed/)).toHaveTextContent('Nobody showed: Analyzing software configurations.');
  const row = part.getByRole('row', { name: /ana/ });
  expect(row).toHaveTextContent('Shown');
  expect(row).toHaveTextContent('Red: Internal tester. Not tried yet.');
  expect(part.queryByText('Identify vulnerabilities')).toBeNull(); // tasks are in the CSV file
  expect(part.getByRole('link', { name: 'ana' })).toHaveAttribute('href', '/players/1/skills');
  expect(part.queryByRole('link', { name: 'gone' })).toBeNull();
});

it('lets the referee change who worked on a flag', async () => {
  show('/reports/5', [200, report({ skills: skills() })]);
  await screen.findByRole('region', { name: 'Skills' });
  expect(section('Skills').getByText(/not confirmed/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Change who worked on red-user, Alpha, round 1' }));
  fireEvent.click(screen.getByRole('checkbox', { name: 'ben' }));
  fireEvent.click(screen.getByRole('button', { name: 'Save' }));
  await waitFor(() => expect(asked).toContain('/api/v2/drills/5/skills/workers'));
  await waitFor(() => expect(screen.queryByRole('checkbox', { name: 'ben' })).toBeNull());
});

it('leaves the skills out of an exercise that recorded none', async () => {
  show('/reports/5', [200, report({ skills: null })]);
  await screen.findByRole('region', { name: 'Players' });
  expect(screen.queryByRole('region', { name: 'Skills' })).toBeNull();
});

it("shows what each Blue team did in each round, and nothing without Blue's work", async () => {
  const blue = {
    round: 'Round 1', team: 'Alpha',
    points: { questions: 18, fixes: 60, bonus: 5, services: -50, report: 20 },
    questions: [
      { prompt: 'Which account?', state: 'right', answer: 'svc_app', tries: 2, worth: 20 },
      { prompt: 'Which address?', state: 'wrong', answer: '10.0.0.9', tries: 1, worth: 20 },
      { prompt: 'When?', state: 'not_reached', answer: null, tries: 0, worth: 20 },
    ],
    fixes: [{ prompt: 'Close the share', state: 'undone', worth: 60 }],
    report: { status: 'marked', marks: [{ part: 'Timeline', score: 20, reason: 'Clear' }] },
  };
  show('/reports/5', [200, report({ blue: [blue] })]);
  expect(await screen.findByRole('heading', { name: 'Round 1 · Alpha' })).toBeInTheDocument();
  const part = section("Blue's work");
  expect(part.getByText('53 points')).toBeInTheDocument();
  expect(part.getByText('Questions 18 · Fixes 60 · First-team bonus 5 · Services down -50 · Incident report 20')).toBeInTheDocument();
  const line = (text: RegExp) => part.getByText(text, { selector: 'span.min-w-0' }).closest('li');
  expect(line(/Which account/)).toHaveTextContent('answered svc_app, 2 tries, worth 20Right');
  expect(line(/Which address/)).toHaveTextContent('Wrong');
  expect(line(/When/)).toHaveTextContent('Red never got here: half points');
  expect(line(/Close the share/)).toHaveTextContent('Undone before the end');
  expect(part.getByText(/Timeline:/)).toHaveTextContent('Timeline: 20 · Clear');
  client.clear();
});

it("leaves Blue's work out where Blue had none", async () => {
  show('/reports/5', [200, report({ blue: [] })]);
  await screen.findByRole('region', { name: 'Key moments' });
  expect(screen.queryByRole('region', { name: "Blue's work" })).toBeNull();
});
