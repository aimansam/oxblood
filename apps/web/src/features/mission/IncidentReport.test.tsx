import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { IncidentReport } from './IncidentReport';
import type { Mission } from './api';
import type { Report } from './report';

const mission = (extra: Partial<Mission> = {}): Mission => ({
  id: 5, title: 'Bank', state: 'ended', scenario: 'Bank', scheduled_start_at: null, ended_at: null, duration_limit_minutes: 60, team_play: true,
  side: 'blue', next_round: null, clock: null, points: null, objectives_done: null, objectives_total: null, guide: [], vpn: null, positions: [], skills: [], ...extra,
});

const PARTS = [
  { key: 'what_happened', title: 'What happened', help: 'Plain.' },
  { key: 'timeline', title: 'Timeline', help: 'In order.' },
  { key: 'affected', title: 'What was affected', help: 'Name them.' },
  { key: 'actions', title: 'What we did', help: 'The fixes.' },
  { key: 'prevention', title: 'What to change', help: 'One step.' },
];

const report = (extra: Partial<Report> = {}): Report => ({
  enabled: true, status: 'draft', parts: PARTS, answers: {}, prefill: [], marks: {}, points: 0, is_captain: true, can_edit: true, can_submit: true, ...extra,
});

let current: Report;
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

const show = (m: Mission) => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: Request | string) => {
      const url = typeof input === 'string' ? input : input.url;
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

it('shows nothing to a player who is not Blue', async () => {
  current = report();
  show(mission({ side: 'red' }));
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
  expect(screen.getByText('Referee: Missing.')).toBeInTheDocument();
  expect(screen.queryByRole('textbox')).toBeNull();
});
