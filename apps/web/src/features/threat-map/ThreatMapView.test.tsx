import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { ThreatMapPage } from './ThreatMapView';

afterEach(() => vi.unstubAllGlobals());

/** `one` is what the server says about exercise 1, which is not in the list; a number fails with that code. */
const show = (role: string, one: object | number, list = 200) => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: Request | string) => {
      const { pathname } = new URL(typeof input === 'string' ? input : input.url, 'http://x');
      const [status, body] = pathname.endsWith('/me') ? [200, { sub: 'x', role }] : pathname.endsWith('/drills') ? [list, { drills: [] }] : typeof one === 'number' ? [one, { detail: 'no' }] : [200, one];
      return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
    }),
  );
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={['/live/1']}>
        <Routes>
          <Route path="/live/:id" element={<ThreatMapPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
};

it('tells a player that the exercise has ended, with a way back', async () => {
  show('red', 409);
  expect(await screen.findByText('This exercise has ended')).toBeInTheDocument();
  expect(screen.getByRole('link', { name: 'Back to my mission' })).toHaveAttribute('href', '/mission');
});

it('tells a missing exercise from a server that does not answer', async () => {
  show('admin', 404);
  expect(await screen.findByText('This exercise is not available')).toBeInTheDocument();
  expect(screen.getByRole('link', { name: 'Back to exercises' })).toHaveAttribute('href', '/exercises');
});

it('offers another try when the list could not be loaded', async () => {
  show('admin', 404, 503);
  expect(await screen.findByRole('alert')).toHaveTextContent('The exercise could not be loaded.');
  expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument();
});
