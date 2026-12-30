import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { Timeline } from './Timeline';
import type { Mission } from './api';
import type { Timeline as TimelineData } from './timeline';

const mission = (extra: Partial<Mission> = {}): Mission => ({
  id: 5, title: 'Bank', state: 'ended', scenario: 'Bank', scheduled_start_at: null, ended_at: null, duration_limit_minutes: 60, team_play: true,
  side: 'blue', next_round: null, clock: null, points: null, objectives_done: null, objectives_total: null, guide: [], vpn: null, positions: [], skills: [], ...extra,
});

let data: TimelineData;
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

const show = (m: Mission) => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: Request | string) => {
      const url = typeof input === 'string' ? input : input.url;
      if (url.includes('/timeline')) return json(200, data);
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
  data = { available: true, steps: [] };
  show(mission({ state: 'live' }));
  await waitFor(() => expect(screen.queryByRole('region', { name: 'Attack timeline' })).toBeNull());
  expect((globalThis.fetch as unknown as { mock: { calls: unknown[] } }).mock.calls.length).toBe(0);
});

it('stays hidden when the server holds the timeline back', async () => {
  data = { available: false, steps: [] };
  show(mission());
  await waitFor(() => expect(globalThis.fetch).toHaveBeenCalled());
  expect(screen.queryByRole('region', { name: 'Attack timeline' })).toBeNull();
});

it('lists the steps in order with their value and evidence once play is over', async () => {
  data = {
    available: true,
    steps: [
      { step: 'When did the attacker log in?', at: null, value: '09:14', evidence: 'Jan 5 09:14:02 dc01 sshd: Accepted password for it_admin' },
      { step: 'Which account was stolen?', at: null, value: 'svc_app', evidence: null },
    ],
  };
  show(mission());
  expect(await screen.findByRole('region', { name: 'Attack timeline' })).toBeInTheDocument();
  expect(screen.getByText('When did the attacker log in?')).toBeInTheDocument();
  expect(screen.getByText('09:14')).toBeInTheDocument();
  expect(screen.getByText(/Accepted password for it_admin/)).toBeInTheDocument();
  expect(screen.getByText('svc_app')).toBeInTheDocument();
});
