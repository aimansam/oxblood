import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import type { Drill } from '@/api/types';
import { LiveRangeReact } from './LiveRangeReact';

const topology = {
  drill_id: 1,
  status: 'active',
  scenario: { spec: { spec: { assets: [{ role: 'dmz_gateway', template: 'tpl-debian-base', networks: ['dmz'] }], networks: [{ name: 'dmz', vlan_id: 230, cidr: '10.0.1.0/24' }] } } },
  assets: [{ id: 1, role: 'dmz_gateway', status: 'running' }],
};

afterEach(() => vi.unstubAllGlobals());

it('keeps a half-typed flag when the map finishes loading', async () => {
  let showMap = () => {};
  const mapLoaded = new Promise<void>((resolve) => (showMap = resolve));
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: Request | string) => {
      const isMap = (typeof input === 'string' ? input : input.url).includes('/threat-map');
      if (isMap) await mapLoaded;
      return new Response(JSON.stringify(isMap ? topology : { detail: 'not needed here' }), { status: isMap ? 200 : 404, headers: { 'Content-Type': 'application/json' } });
    }),
  );
  const drill = { id: 1, title: 'Friday drill', status: 'active', drill_type: 'individual' } as unknown as Drill;
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <LiveRangeReact drill={drill} user={{ sub: 'red.player', role: 'red' }} />
      </MemoryRouter>
    </QueryClientProvider>,
  );

  expect(screen.getByText('Loading range graph')).toBeInTheDocument();
  const box = screen.getByLabelText('Flag');
  fireEvent.change(box, { target: { value: 'FLAG{half' } });
  box.focus();
  await act(async () => showMap());
  expect(await screen.findByText('1/1')).toBeInTheDocument(); // the map has arrived
  expect(screen.queryByText('Loading range graph')).not.toBeInTheDocument();

  expect(screen.getByLabelText('Flag')).toBe(box); // the same input, so the cursor stays in it too
  expect(box).toHaveValue('FLAG{half');
  expect(box).toHaveFocus();
  expect(screen.getByRole('button', { name: 'Submit' })).toBeEnabled();
});
