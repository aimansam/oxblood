import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { type UpdateInfo, UpdatesTab } from './UpdatesTab';

const base: UpdateInfo = {
  current: 'v1.0.0', current_build: 'aaaaaaa', built_at: '2026-12-01T00:00:00Z', latest: 'v1.1.0', latest_build: 'bbbbbbb', latest_built_at: '2026-12-02T00:00:00Z', available: true,
  changes: { features: ['Name the versions'], fixes: ['Keep a half-typed flag'], other: 2 }, lookup_error: null, previous: '', ready: true, blocked: null, progress: null,
};
const running = { state: 'running', action: 'update', step: 'backup', target: 'v1.1.0', message: 'Backing up the database', updated_at: '' };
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
  expect(await screen.findByRole('region', { name: 'Fixed' })).toHaveTextContent('Keep a half-typed flag');
  expect(screen.getByRole('region', { name: 'New' })).toHaveTextContent('Name the versions');
  expect(screen.getByText('Plus 2 internal changes, such as docs and tests.')).toBeInTheDocument();
  expect(screen.getByText(/\(aaaaaaa\) from/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Update now' }));
  expect(posts).toEqual([]);
  answer = { ...base, progress: running };
  fireEvent.click(screen.getAllByRole('button', { name: 'Update now' }).at(-1)!);
  expect(await screen.findByText('Backing up the database…')).toBeInTheDocument();
  expect(posts).toEqual([{ action: 'update', version: 'v1.1.0' }]);
  expect(screen.getByText('Back up the database').closest('li')).toHaveAttribute('aria-current', 'step');
  expect(screen.getByRole('button', { name: 'Update now' })).toBeDisabled();

  answer = null; // the app is away
  await later();
  expect(await screen.findByText(/reconnects by itself/)).toBeInTheDocument();
  expect(reload).not.toHaveBeenCalled();

  answer = { ...base, current: 'v1.1.0', available: false, previous: 'v1.0.0', progress: { ...running, state: 'done', message: 'OxBlood now runs v1.1.0.' } };
  await later();
  expect(await screen.findByText('OxBlood now runs v1.1.0.')).toBeInTheDocument();
  expect(reload).toHaveBeenCalledTimes(1);
});

it('does not reload when the old version came back', async () => {
  answer = { ...base, progress: running };
  show();
  await screen.findByText('Backing up the database…');
  answer = { ...base, progress: { ...running, state: 'rolled_back', message: 'OxBlood is back on v1.0.0.' } };
  await later();
  expect(await screen.findByText('OxBlood is back on v1.0.0.')).toBeInTheDocument();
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

it('reloads after going back to a version from before releases had names', async () => {
  answer = { ...base, progress: { ...running, action: 'back' } };
  show();
  await screen.findByText('Backing up the database…');
  // That version's API: no build codes, and the changes as a plain list.
  answer = { ...base, current: 'sha-1234567', current_build: undefined, latest_build: undefined, changes: ['feat: x'], progress: { ...running, state: 'done', message: 'OxBlood now runs sha-1234567.' } } as unknown as UpdateInfo;
  await later();
  expect(await screen.findByText('OxBlood now runs sha-1234567.')).toBeInTheDocument();
  expect(reload).toHaveBeenCalledTimes(1);
});
