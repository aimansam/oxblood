import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { Toaster } from 'sonner';
import { afterEach, expect, it, vi } from 'vitest';
import { ReportsTab } from './ReportsTab';
import type { RefReport } from './api';

const PARTS = [
  { key: 'what_happened', title: 'What happened', help: 'Plain.' },
  { key: 'timeline', title: 'Timeline', help: 'In order.' },
  { key: 'affected', title: 'What was affected', help: 'Name them.' },
  { key: 'actions', title: 'What we did', help: 'The fixes.' },
  { key: 'prevention', title: 'What to change', help: 'One step.' },
];

const report = (extra: Partial<RefReport> = {}): RefReport => ({
  id: 7, team_id: 2, team: 'Bravo', round: 'Round 1', status: 'submitted', can_mark: true, parts: PARTS,
  answers: { what_happened: 'A phishing email.', timeline: '', affected: '', actions: '', prevention: '' },
  marks: {}, points: 0, submitted_at: '2026-12-29T08:00:00Z', marked_by: null, ...extra,
});

const drill = (enabled: boolean, status: string) => ({ id: 3, title: 'Live cup', status, drill_type: 'team', max_participants: 10, environment_config: enabled ? { blue_report: { enabled: true } } : {} });

let calls: string[] = [];
type Answers = Record<string, [number, unknown]>;
const show = (over: Answers = {}, enabled = true, phase = 'active') => {
  calls = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: Request | string, init?: RequestInit) => {
      const { pathname } = new URL(typeof input === 'string' ? input : input.url, 'http://x');
      const method = typeof input === 'string' ? (init?.method ?? 'GET') : input.method;
      if (method !== 'GET') calls.push(`${method} ${pathname} ${typeof input === 'string' ? (init?.body ?? '') : ''}`.trim());
      const last = pathname.split('/').pop() as string;
      const answers: Answers = {
        '/api/v2/drills': [200, { drills: [drill(enabled, phase)] }],
        reports: [200, [report()]],
        enable: [200, { enabled: !enabled }],
        mark: [200, { id: 7, points: 70, status: 'marked' }],
        ...over,
      };
      const [status, body] = answers[pathname] ?? answers[last] ?? [200, {}];
      return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
    }),
  );
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Toaster />
      <ReportsTab drillId={3} />
    </QueryClientProvider>,
  );
};

afterEach(() => vi.unstubAllGlobals());

it('switches the report before the start only, and shows no reports while it is off', async () => {
  const page = show({}, false);
  expect(await screen.findByText(/It can only be switched before the start/)).toBeInTheDocument();
  expect(screen.queryByRole('button')).toBeNull();
  page.unmount();
  show({}, false, 'scheduled');
  fireEvent.click(await screen.findByRole('button', { name: 'Switch on' }));
  expect(screen.queryByText('Bravo · Round 1')).toBeNull();
  await waitFor(() => expect(calls).toEqual(['POST /api/v2/drills/3/report/enable {"enabled":true}']));
});

it('lists a submitted report and marks each part, sending the scores', async () => {
  show();
  expect(await screen.findByText('Bravo · Round 1')).toBeInTheDocument();
  expect(screen.getByText('A phishing email.')).toBeInTheDocument();
  // Nothing is a zero by accident: every part needs a mark first.
  fireEvent.change(screen.getByLabelText('Mark for What happened'), { target: { value: '20' } });
  expect(screen.getByRole('button', { name: 'Save marks' })).toBeDisabled();
  for (const p of PARTS.slice(1)) fireEvent.change(screen.getByLabelText(`Mark for ${p.title}`), { target: { value: '0' } });
  expect(screen.getByText('Total: 20 / 100')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Save marks' }));
  await waitFor(() => expect(calls.length).toBe(1));
  const body = JSON.parse(calls[0].replace('POST /api/v2/drills/3/reports/7/mark ', ''));
  expect(body.marks.what_happened.score).toBe(20);
  expect(body.marks.prevention.score).toBe(0);
});

it('says when no team has written a report yet', async () => {
  show({ reports: [200, []] });
  expect(await screen.findByText('No reports yet')).toBeInTheDocument();
});
