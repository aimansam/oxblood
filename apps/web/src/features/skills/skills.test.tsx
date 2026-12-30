import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import type { ReactNode } from 'react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { FlagPanel } from '../threat-map/FlagPanel';
import { MySkillsPage, PlayerSkillsPage } from './SkillsPages';

type Answer = [number, unknown];
let sent: { path: string; body: unknown }[];
const show = (page: ReactNode, answers: Record<string, Answer | (() => Answer)>, path = '/') => {
  sent = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: Request | string, init?: RequestInit) => {
      const { pathname } = new URL(typeof input === 'string' ? input : input.url, 'http://x');
      if (init?.body) sent.push({ path: pathname, body: JSON.parse(String(init.body)) });
      const answer = answers[pathname] ?? [404, { detail: 'no' }];
      const [status, body] = typeof answer === 'function' ? answer() : answer;
      return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
    }),
  );
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false, retryDelay: 1 } } })}>
      <MemoryRouter initialEntries={[path]}>{page}</MemoryRouter>
    </QueryClientProvider>,
  );
};
afterEach(() => vi.unstubAllGlobals());

// --- after a correct flag ---------------------------------------------------

const SUBMIT = '/api/v2/submissions';
const WORKERS = '/api/v2/drills/4/skills/workers';
const ask = (flag_id: number) => ({ flag_id, round_id: 2, team_id: 3, members: [{ user_id: 1, name: 'ana', ticked: true }, { user_id: 2, name: 'ben', ticked: false }] });
const right = (learned: unknown): Answer => [200, { is_correct: true, points_earned: 50, learned }];
const send = (flag: string) => {
  fireEvent.change(screen.getByLabelText('Flag'), { target: { value: flag } });
  fireEvent.click(screen.getByRole('button', { name: 'Submit' }));
};

it('asks the team who worked on it, saves the names, and lets them be changed', async () => {
  show(<FlagPanel drillId={4} />, { [SUBMIT]: right({ skills: ['Assessing application vulnerabilities'], ask: ask(9) }), [WORKERS]: [200, { ok: true }] });
  send('FLAG{x}');
  expect(await screen.findByText('Assessing application vulnerabilities')).toBeInTheDocument();
  expect(screen.getByRole('checkbox', { name: 'ana' })).toBeChecked();
  fireEvent.click(screen.getByRole('checkbox', { name: 'ana' }));
  expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled(); // somebody did it
  fireEvent.click(screen.getByRole('checkbox', { name: 'ben' }));
  fireEvent.click(screen.getByRole('button', { name: 'Save' }));
  expect(await screen.findByText('Worked on by ben.')).toBeInTheDocument();
  expect(sent.at(-1)).toEqual({ path: WORKERS, body: { flag_id: 9, round_id: 2, team_id: 3, user_ids: [2] } });
  fireEvent.click(screen.getByRole('button', { name: 'Change' }));
  expect(screen.getByRole('checkbox', { name: 'ana' })).not.toBeChecked();
  expect(screen.getByRole('checkbox', { name: 'ben' })).toBeChecked();
});

it('skipping sends nothing, and a second flag keeps the first question', async () => {
  let n = 0;
  show(<FlagPanel drillId={4} />, { [SUBMIT]: () => right({ skills: ['Skill'], ask: ask(++n) }) });
  send('FLAG{x}');
  await screen.findByText('Who worked on this?');
  send('FLAG{y}');
  await waitFor(() => expect(screen.getAllByText('Who worked on this?')).toHaveLength(2));
  fireEvent.click(screen.getAllByRole('button', { name: 'Skip' })[0]);
  expect(screen.getAllByText('Who worked on this?')).toHaveLength(1);
  expect(sent.some((s) => s.path === WORKERS)).toBe(false);
});

it('asks nothing in free play, for flags without skills, and for an older server', async () => {
  const answers = [right({ skills: ['Alone'] }), right(null), right(undefined)];
  show(<FlagPanel drillId={4} />, { [SUBMIT]: () => answers.shift() as Answer });
  send('FLAG{x}');
  expect(await screen.findByText('Alone')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Close' }));
  for (const left of [1, 0]) {
    send('FLAG{y}');
    await waitFor(() => expect(answers).toHaveLength(left));
    await waitFor(() => expect(screen.getByLabelText('Flag')).toHaveValue(''));
  }
  expect(screen.queryByText('Who worked on this?')).toBeNull();
  expect(screen.queryByRole('region', { name: 'What you practised' })).toBeNull();
});

it('says why the names could not be saved and keeps them', async () => {
  show(<FlagPanel drillId={4} />, { [SUBMIT]: right({ skills: ['Skill'], ask: ask(1) }), [WORKERS]: [409, { detail: 'The round is over. Ask the operator to change this.' }] });
  send('FLAG{x}');
  fireEvent.click(await screen.findByRole('checkbox', { name: 'ben' }));
  fireEvent.click(screen.getByRole('button', { name: 'Save' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('The round is over.');
  expect(screen.getByRole('checkbox', { name: 'ben' })).toBeChecked();
});

// --- the record -------------------------------------------------------------

const statement = (code: string, label: string, kind: string, state: string, proofs: object[] = []) => ({ code, label, kind, state, proofs });
const proof = { exercise: 'Cup', step: 'Portal.', round: 1, at: '2026-12-29T08:12:00Z', state: 'shown' };
const job = (code: string, name: string, side: string, over = {}) => ({ code, name, side, measured: true, played: true, tasks: 15, skills: 18, statements: [], ...over });
const record = {
  user: 'ana',
  version: '2.2.0',
  exercises: 1,
  positions: [{ name: 'External tester', times: 2 }, { name: 'Log analyst', times: 1 }],
  jobs: [
    job('PD-WRL-007', 'Vulnerability Analysis', 'red', {
      statements: [statement('S0656', 'Assessing application vulnerabilities', 'skill', 'shown', [proof]), statement('S0532', 'Analyzing software configurations', 'skill', 'open'), statement('T1118', 'Identify vulnerabilities', 'task', 'team', [{ ...proof, state: 'team' }])],
    }),
    job('PD-WRL-001', 'Defensive Cybersecurity', 'blue', { measured: false }),
  ],
};

it('shows a player their own skills with the proof, and what is not measured', async () => {
  show(<MySkillsPage />, { '/api/v2/skills/mine': [200, record] });
  const red = within(await screen.findByRole('region', { name: 'Vulnerability Analysis' }));
  expect(red.getByText('You have shown 1 of the 18 skills and 0 of the 15 tasks of this job.')).toBeInTheDocument();
  expect(['Shown by you', 'Not yet', 'Shown by your team'].every((label) => red.getByText(label))).toBe(true);
  expect(red.getByText(/^Cup · round 1 · Portal · .*2026.* · by a teammate$/)).toBeInTheDocument();
  expect(screen.getByText(/External tester \(2 times\), Log analyst/)).toBeInTheDocument();
  expect(within(screen.getByRole('region', { name: 'Defensive Cybersecurity' })).getByText(/Not measured yet/)).toBeInTheDocument();
  expect(screen.getByText(/not a certificate/)).toHaveTextContent('version 2.2.0');
});

it('prints the record, but not an empty one', async () => {
  const print = vi.fn();
  vi.stubGlobal('print', print);
  show(<MySkillsPage />, { '/api/v2/skills/mine': [200, record] });
  fireEvent.click(await screen.findByRole('button', { name: /Print/ }));
  expect(print).toHaveBeenCalled();
});

it('invites a player without skills, and offers another try when they do not load', async () => {
  let answer: Answer = [500, { detail: 'down' }];
  show(<MySkillsPage />, { '/api/v2/skills/mine': () => answer });
  fireEvent.click(await screen.findByRole('button', { name: 'Retry' }, { timeout: 4000 }));
  answer = [200, { ...record, positions: [], jobs: record.jobs.map((j) => ({ ...j, statements: [] })) }];
  expect(await screen.findByText('No skills yet', undefined, { timeout: 4000 })).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /Print/ })).toBeNull();
});

it('shows the teacher the record of one player, or that the account is gone', async () => {
  const page = (
    <Routes>
      <Route path="/players/:id/skills" element={<PlayerSkillsPage />} />
    </Routes>
  );
  show(page, { '/api/v2/skills/players/7': [200, record] }, '/players/7/skills');
  expect(await screen.findByRole('heading', { name: 'Skills of ana' })).toBeInTheDocument();
  expect(screen.getByText('By the team')).toBeInTheDocument();
});

it('says that the account of a player is gone', async () => {
  const page = (
    <Routes>
      <Route path="/players/:id/skills" element={<PlayerSkillsPage />} />
    </Routes>
  );
  show(page, {}, '/players/8/skills');
  expect(await screen.findByText('This player was not found')).toBeInTheDocument();
});
