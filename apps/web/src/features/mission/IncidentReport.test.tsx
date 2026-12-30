import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { IncidentReport } from './IncidentReport';
import type { Mission } from './api';
import type { Report } from './report';

const mission = (extra: Partial<Mission> = {}): Mission => ({
  id: 5, title: 'Bank', state: 'ended', scenario: 'Bank', scheduled_start_at: null, ended_at: null, duration_limit_minutes: 60, team_play: true,
  side: 'blue', next_round: null, clock: null, points: null, objectives_done: null, objectives_total: null, guide: [], vpn: null, accounts: [], positions: [], skills: [], ...extra,
});

const PARTS = [
  { key: 'what_happened', title: 'What happened', help: 'Plain.' },
  { key: 'timeline', title: 'Timeline', help: 'In order.' },
  { key: 'affected', title: 'What was affected', help: 'Name them.' },
  { key: 'actions', title: 'What we did', help: 'The fixes.' },
  { key: 'prevention', title: 'What to change', help: 'One step.' },
];

const report = (extra: Partial<Report> = {}): Report => ({
  enabled: true, round: 'Round 1', closes_at: null, status: 'draft', parts: PARTS, answers: {}, prefill: [], marks: {}, points: 0, is_captain: true, can_edit: true, can_submit: true, ...extra,
});

let current: Report;
let sent: unknown[];
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

const show = (m: Mission) => {
  sent = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: Request | string) => {
      const url = typeof input === 'string' ? input : input.url;
      if (typeof input !== 'string' && input.method !== 'GET') sent.push(await input.clone().json());
      if (url.includes('/report')) return json(200, current);
      return json(404, { detail: `no answer for ${url}` });
    }),
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <IncidentReport mission={m} />
    </QueryClientProvider>,
  );
};

afterEach(() => vi.unstubAllGlobals());

it('asks for nothing for a Red player in an exercise without teams', async () => {
  current = report();
  show(mission({ side: 'red', team_play: false }));
  await waitFor(() => expect(screen.queryByRole('region', { name: 'Incident report' })).toBeNull());
  expect((globalThis.fetch as unknown as { mock: { calls: unknown[] } }).mock.calls.length).toBe(0);
});

it('shows nothing when the report is switched off', async () => {
  current = report({ enabled: false });
  show(mission());
  await waitFor(() => expect(globalThis.fetch).toHaveBeenCalled());
  expect(screen.queryByRole('region', { name: 'Incident report' })).toBeNull();
});

it('offers the five parts with the prefilled times, and saves a draft', async () => {
  current = report({ prefill: [{ prompt: 'When did they log in?', answer: '09:14' }] });
  show(mission());
  expect(await screen.findByRole('region', { name: 'Incident report' })).toBeInTheDocument();
  expect(screen.getByText('Timeline')).toBeInTheDocument();
  expect(screen.getByText('09:14')).toBeInTheDocument();
  expect(screen.getAllByRole('textbox')).toHaveLength(5);
  fireEvent.click(screen.getByRole('button', { name: 'Save draft' }));
  expect(await screen.findByText('Saved.')).toBeInTheDocument();
});

it('shows the captain the send-in button, and a non-captain a note instead', async () => {
  current = report({ is_captain: false, can_submit: false });
  show(mission());
  expect(await screen.findByText('Your team captain sends it in.')).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /Send in/ })).toBeNull();
});

it('shows a marked report read-only with the marks and total', async () => {
  current = report({
    status: 'marked', can_edit: false, can_submit: false, points: 70,
    answers: { what_happened: 'A phishing email.', timeline: 'Login at 09:14.', affected: 'The file server.', actions: 'We reset the password.', prevention: 'Train staff.' },
    marks: { what_happened: { score: 20, reason: 'Clear.' }, timeline: { score: 20, reason: '' }, affected: { score: 10, reason: '' }, actions: { score: 20, reason: '' }, prevention: { score: 0, reason: 'Missing.' } },
  });
  show(mission());
  expect(await screen.findByText('70 / 100 pts')).toBeInTheDocument();
  expect(screen.getByText('A phishing email.')).toBeInTheDocument();
  expect(screen.getByText('Operator: Missing.')).toBeInTheDocument();
  expect(screen.queryByRole('textbox')).toBeNull();
});

it('stays after the round, when the team has no side, and says until when', async () => {
  current = report({ closes_at: '2027-01-05T11:15:00Z' });
  show(mission({ state: 'live', side: null }));
  expect(await screen.findByText(/Open until/)).toBeInTheDocument();
  expect(screen.getByText('Incident report: Round 1')).toBeInTheDocument();
});

it('sends only the part this player changed, so a teammate keeps theirs', async () => {
  current = report({ answers: { what_happened: 'Written by a teammate.' } });
  show(mission());
  fireEvent.change(await screen.findByLabelText('What we did'), { target: { value: 'Reset the password.' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save draft' }));
  await screen.findByText('Saved.');
  expect(sent).toEqual([{ answers: { actions: 'Reset the password.' } }]);
});
