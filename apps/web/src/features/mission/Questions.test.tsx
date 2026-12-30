import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { Questions } from './Questions';
import type { Mission } from './api';
import type { Question } from './questions';

const mission = (extra: Partial<Mission> = {}): Mission => ({
  id: 5, title: 'Bank', state: 'live', scenario: 'Bank', scheduled_start_at: null, ended_at: null, duration_limit_minutes: 60, team_play: true,
  side: 'blue', next_round: null, clock: null, points: null, objectives_done: null, objectives_total: null, guide: [], vpn: null, accounts: [], positions: [], skills: [], ...extra,
});

const q = (extra: Partial<Question> = {}): Question => ({
  id: 1, key: 'q1-entry-host', prompt: 'From which machine did the attacker enter?', field: 'source_ip', points: 20, tries_left: 3, answered: false, correct: false, your_answer: null, ...extra,
});

type Answer = [number, unknown];
let questions: Question[];
let answerReply: Answer;

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

const show = (m: Mission) => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: Request | string) => {
      const url = typeof input === 'string' ? input : input.url;
      const method = typeof input === 'string' ? 'GET' : input.method;
      if (method === 'POST' && url.includes('/answer')) return json(answerReply[0], answerReply[1]);
      if (url.includes('/questions')) return json(200, questions);
      return json(404, { detail: `no answer for ${url}` });
    }),
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <Questions mission={m} />
    </QueryClientProvider>,
  );
};

afterEach(() => vi.unstubAllGlobals());

it('lists the questions with points and tries, and an answer box only where it can be answered', async () => {
  questions = [q(), q({ id: 2, prompt: 'When did they sign in?', field: 'time', points: 40, correct: true, answered: true, tries_left: 2, your_answer: '10:05' })];
  show(mission());
  expect(await screen.findByRole('region', { name: 'Investigation questions' })).toBeInTheDocument();
  expect(screen.getByText('From which machine did the attacker enter?')).toBeInTheDocument();
  expect(screen.getByText('20 pts')).toBeInTheDocument();
  expect(screen.getByText('3 tries left')).toBeInTheDocument();
  expect(screen.getByLabelText('Answer: From which machine did the attacker enter?')).toBeInTheDocument();
  // The answered one shows the team's own answer and no box.
  expect(screen.getByText('10:05')).toBeInTheDocument();
  expect(screen.getByText('Correct')).toBeInTheDocument();
  expect(screen.queryByLabelText('Answer: When did they sign in?')).toBeNull();
});

it('reports a correct answer with its points', async () => {
  questions = [q()];
  answerReply = [200, { is_correct: true, points_earned: 20, tries_left: 2, first_blood: true, first_blood_bonus: 5 }];
  show(mission());
  const box = await screen.findByLabelText('Answer: From which machine did the attacker enter?');
  fireEvent.change(box, { target: { value: 'DMZ01' } });
  fireEvent.click(screen.getByRole('button', { name: 'Answer' }));
  expect(await screen.findByText('Correct. +20 points (+5 first-answer bonus).')).toBeInTheDocument();
});

it('shows the server reason for a wrong answer', async () => {
  questions = [q()];
  answerReply = [200, { is_correct: false, points_earned: 0, tries_left: 1, first_blood: false, first_blood_bonus: 0, message: 'Not what the log shows. 1 try left.' }];
  show(mission());
  fireEvent.change(await screen.findByLabelText('Answer: From which machine did the attacker enter?'), { target: { value: 'WS01' } });
  fireEvent.click(screen.getByRole('button', { name: 'Answer' }));
  expect(await screen.findByText('Not what the log shows. 1 try left.')).toBeInTheDocument();
});

it('shows nothing to a player who is not Blue', async () => {
  questions = [q()];
  const fetchSpy = show(mission({ side: 'red' }));
  await waitFor(() => expect(screen.queryByRole('region', { name: 'Investigation questions' })).toBeNull());
  // It never asks the server for a side that has no questions.
  expect(fetchSpy).toBeDefined();
  expect((globalThis.fetch as unknown as { mock: { calls: unknown[] } }).mock.calls.length).toBe(0);
});
