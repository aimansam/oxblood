import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { type UpdateInfo, UpdatesTab } from './UpdatesTab';

const base: UpdateInfo = {
  current: 'sha-aaaaaaa', built_at: '2026-12-01T00:00:00Z', latest: 'sha-bbbbbbb', latest_built_at: '2026-12-02T00:00:00Z', available: true,
  changes: ['fix(web): keep a half-typed flag'], lookup_error: null, previous: '', ready: true, blocked: null, progress: null,
};
const running = { state: 'running', action: 'update', step: 'backup', target: 'sha-bbbbbbb', message: 'Backing up the database', updated_at: '' };
let answer: UpdateInfo | null = base;
const posts: unknown[] = [];
const reload = vi.fn();

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  answer = base;
  posts.length = 0;
  reload.mockClear();
  vi.stubGlobal('fetch', vi.fn(async (_url: string, init?: RequestInit) => {
    if (init?.method === 'POST') posts.push(JSON.parse(String(init.body)));
    if (!answer) throw new TypeError('Failed to fetch');
    return new Response(JSON.stringify(answer), { status: 200 });
  }));
});
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

const show = () => render(<QueryClientProvider client={new QueryClient()}><UpdatesTab reload={reload} /></QueryClientProvider>);
const later = () => act(() => vi.advanceTimersByTimeAsync(2_100));

it('updates after a confirmation, survives the restart and then loads the new page', async () => {
  show();
  expect(await screen.findByText('fix(web): keep a half-typed flag')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Update now' }));
  expect(posts).toEqual([]);
  answer = { ...base, progress: running };
  fireEvent.click(screen.getAllByRole('button', { name: 'Update now' }).at(-1)!);
  expect(await screen.findByText('Backing up the database…')).toBeInTheDocument();
  expect(posts).toEqual([{ action: 'update', version: 'sha-bbbbbbb' }]);
  expect(screen.getByText('Back up the database').closest('li')).toHaveAttribute('aria-current', 'step');
  expect(screen.getByRole('button', { name: 'Update now' })).toBeDisabled();

  answer = null; // the app is away
  await later();
  expect(await screen.findByText(/reconnects by itself/)).toBeInTheDocument();
  expect(reload).not.toHaveBeenCalled();

  answer = { ...base, current: 'sha-bbbbbbb', available: false, previous: 'sha-aaaaaaa', progress: { ...running, state: 'done', message: 'OxBlood now runs sha-bbbbbbb.' } };
  await later();
  expect(await screen.findByText('OxBlood now runs sha-bbbbbbb.')).toBeInTheDocument();
  expect(reload).toHaveBeenCalledTimes(1);
});

it('does not reload when the old version came back', async () => {
  answer = { ...base, progress: running };
  show();
  await screen.findByText('Backing up the database…');
  answer = { ...base, progress: { ...running, state: 'rolled_back', message: 'OxBlood is back on sha-aaaaaaa.' } };
  await later();
  expect(await screen.findByText('OxBlood is back on sha-aaaaaaa.')).toBeInTheDocument();
  expect(reload).not.toHaveBeenCalled();
});

it('explains what is in the way', async () => {
  answer = { ...base, blocked: '“Friday” is running. Stop it first.', ready: false, previous: 'sha-1234567' };
  show();
  expect(await screen.findByText(/“Friday” is running/)).toBeInTheDocument();
  expect(screen.getByText('scripts/update.sh --setup')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Update now' })).toBeDisabled();
  expect(screen.getByRole('button', { name: 'Go back to sha-1234567' })).toBeDisabled();
});
