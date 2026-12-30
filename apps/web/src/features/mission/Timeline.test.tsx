import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { Timeline } from './Timeline';
import type { Mission } from './api';
import type { Timeline as TimelineData } from './timeline';

const mission = (extra: Partial<Mission> = {}): Mission => ({
  id: 5, title: 'Bank', state: 'ended', scenario: 'Bank', scheduled_start_at: null, ended_at: null, duration_limit_minutes: 60, team_play: true,
  side: 'blue', next_round: null, clock: null, points: null, objectives_done: null, objectives_total: null, guide: [], vpn: null, accounts: [], positions: [], skills: [], ...extra,
});

let data: TimelineData;
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

const show = (m: Mission) => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: Request | string) => {
      const url = typeof input === 'string' ? input : input.url;
      if (url.endsWith('/drills/5/attack-timeline')) return json(200, data);
      return json(404, { detail: `no answer for ${url}` });
    }),
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <Timeline mission={m} />
    </QueryClientProvider>,
  );
};

afterEach(() => vi.unstubAllGlobals());

it('asks for nothing while the exercise is still live', async () => {
  data = { available: true, rounds: [] };
  show(mission({ state: 'live' }));
  await waitFor(() => expect(screen.queryByRole('region', { name: 'Attack timeline' })).toBeNull());
  expect((globalThis.fetch as unknown as { mock: { calls: unknown[] } }).mock.calls.length).toBe(0);
});

it('stays hidden when the server holds the timeline back', async () => {
  data = { available: false, rounds: [] };
  show(mission());
  await waitFor(() => expect(globalThis.fetch).toHaveBeenCalled());
  expect(screen.queryByRole('region', { name: 'Attack timeline' })).toBeNull();
});

it('lists each round with its times, evidence and the team\'s own answers once play is over', async () => {
  data = {
    available: true,
    rounds: [
      {
        round: 'Round 1',
        steps: [
          { step: 'When did the attacker log in?', at: '2027-01-05T09:14:02Z', value: null, evidence: '4624 it_admin 10.30.40.40', your_answer: '09:14', correct: true },
          { step: 'Which account was stolen?', at: '2027-01-05T09:15:00Z', value: 'svc_app', evidence: null, your_answer: 'it_admin', correct: false },
        ],
      },
      { round: 'Round 2', steps: [{ step: 'When did the attacker log in?', at: '2027-01-05T11:00:00Z', value: null, evidence: null, your_answer: null, correct: null }] },
    ],
  };
  show(mission({ side: null }));
  expect(await screen.findByRole('region', { name: 'Attack timeline' })).toBeInTheDocument();
  expect(screen.getByText('Round 2')).toBeInTheDocument();
  expect(screen.getByText('09:14:02 UTC')).toBeInTheDocument();
  expect(screen.getByText('4624 it_admin 10.30.40.40')).toBeInTheDocument();
  expect(screen.getByText('svc_app')).toBeInTheDocument();
  expect(screen.getByText('(right)')).toBeInTheDocument();
  expect(screen.getByText('(wrong)')).toBeInTheDocument();
});
