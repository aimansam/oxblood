import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { Fixes } from './Fixes';
import type { Mission } from './api';
import type { Fix } from './fixes';

const mission = (extra: Partial<Mission> = {}): Mission => ({
  id: 5, title: 'Bank', state: 'live', scenario: 'Bank', scheduled_start_at: null, ended_at: null, duration_limit_minutes: 60, team_play: true,
  side: 'blue', next_round: null, clock: null, points: null, objectives_done: null, objectives_total: null, guide: [], vpn: null, accounts: [], positions: [], skills: [], ...extra,
});

const f = (extra: Partial<Fix> = {}): Fix => ({
  id: 1, key: 'f1-stop-svc-app', prompt: 'Stop the stolen service account svc_app.', points: 60, position: 'responder', passed: false, detail: null, open: true, ...extra,
});

let fixes: Fix[];
let checkReply: [number, unknown];

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

const show = (m: Mission) => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: Request | string) => {
      const url = typeof input === 'string' ? input : input.url;
      const method = typeof input === 'string' ? 'GET' : input.method;
      if (method === 'POST' && url.includes('/check')) return json(checkReply[0], checkReply[1]);
      if (url.includes('/fixes')) return json(200, fixes);
      return json(404, { detail: `no answer for ${url}` });
    }),
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <Fixes mission={m} />
    </QueryClientProvider>,
  );
};

afterEach(() => vi.unstubAllGlobals());

it('lists the fixes with points, a Fixed chip, and a check button only where it can be checked', async () => {
  fixes = [f(), f({ id: 2, prompt: 'Close the share to guests.', points: 40, passed: true, detail: 'Guests are refused and staff can still read the share.' })];
  show(mission());
  expect(await screen.findByRole('region', { name: 'Fixes' })).toBeInTheDocument();
  expect(screen.getByText('Stop the stolen service account svc_app.')).toBeInTheDocument();
  expect(screen.getByText('60 pts')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Check my fix' })).toBeInTheDocument();
  // The passed one shows its note, the Fixed chip, and no button.
  expect(screen.getByText('Fixed')).toBeInTheDocument();
  expect(screen.getByText('Guests are refused and staff can still read the share.')).toBeInTheDocument();
  expect(screen.getAllByRole('button', { name: 'Check my fix' })).toHaveLength(1);
});

it('reports a fix that holds with its points', async () => {
  fixes = [f()];
  checkReply = [200, { passed: true, ran: true, awarded: true, already: false, points_earned: 60, first_blood_bonus: 15, detail: 'The stolen password is refused.' }];
  show(mission());
  fireEvent.click(await screen.findByRole('button', { name: 'Check my fix' }));
  expect(await screen.findByText('Fixed. +60 points (+15 first-team bonus).')).toBeInTheDocument();
});

it('shows the server reason for a fix that does not hold yet', async () => {
  fixes = [f()];
  checkReply = [200, { passed: false, ran: true, awarded: false, already: false, points_earned: 0, first_blood_bonus: 0, detail: 'The stolen password still works.' }];
  show(mission());
  fireEvent.click(await screen.findByRole('button', { name: 'Check my fix' }));
  expect(await screen.findByText('The stolen password still works.')).toBeInTheDocument();
});

it('disables checking before fixing opens, with a note', async () => {
  fixes = [f({ open: false })];
  show(mission());
  expect(await screen.findByText(/Fixing opens thirty minutes into the round\./)).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: 'Check my fix' })).toBeNull();
  expect(screen.getByText('Opens later')).toBeInTheDocument();
});

it('shows nothing to a player who is not Blue', async () => {
  fixes = [f()];
  show(mission({ side: 'red' }));
  await waitFor(() => expect(screen.queryByRole('region', { name: 'Fixes' })).toBeNull());
  expect((globalThis.fetch as unknown as { mock: { calls: unknown[] } }).mock.calls.length).toBe(0);
});
