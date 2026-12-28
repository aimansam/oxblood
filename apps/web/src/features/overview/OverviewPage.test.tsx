import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { WizardProvider } from '../wizard/WizardProvider';
import { OverviewPage } from './OverviewPage';

interface Answers {
  drills?: unknown[] | number;
  activity?: unknown[] | number;
  scenarios?: unknown[] | number;
  role?: string;
}

/** Each part answers with its list, or fails with a status. */
function show({ drills = [], activity = [], scenarios = [], role = 'admin' }: Answers) {
  const answer = (url: string): [unknown, unknown] => {
    if (url.includes('/api/v1/me')) return [null, { sub: 'nadia', role }];
    if (url.includes('/activity')) return [activity, { items: activity }];
    if (url.includes('/api/v2/drills')) return [drills, { drills }];
    return [scenarios, { items: scenarios }];
  };
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: Request | string) => {
      const [value, body] = answer(typeof input === 'string' ? input : input.url);
      const status = typeof value === 'number' ? value : 200;
      return new Response(JSON.stringify(status === 200 ? body : {}), { status, headers: { 'Content-Type': 'application/json' } });
    }),
  );
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <WizardProvider>
          <OverviewPage />
        </WizardProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

afterEach(() => vi.unstubAllGlobals());

const drill = (id: number, status: string, title: string, extra = {}) => ({ id, title, status, drill_type: 'individual', scenario_id: 1, created_at: `2026-11-0${id}T00:00:00`, ...extra });
const line = { id: 1, text: 'Exercise started', drill_id: 2, drill_title: 'Friday drill', actor: 'nadia', at: '2026-11-01T00:00:00', problem: null };

describe('OverviewPage', () => {
  it('opens the live exercise directly and dates it by its start', async () => {
    show({ drills: [drill(1, 'active', 'Friday drill', { actual_start_at: '2026-11-05T00:00:00' }), drill(2, 'scheduled', 'Other')], activity: [line], scenarios: [{ id: 1 }, { id: 2 }] });
    expect(await screen.findByRole('heading', { name: 'Live exercise' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open live range' })).toHaveAttribute('href', '/live/1');
    expect(screen.getAllByText(/^Started /)).toHaveLength(2);
    expect(await screen.findByRole('link', { name: 'Organizations: 2' })).toHaveAttribute('href', '/organizations');
    const activity = await screen.findByRole('link', { name: /Exercise started/ });
    expect(activity).toHaveTextContent('Exercise started · Friday drill · by nadia');
    expect(activity).toHaveAttribute('href', '/exercises?drill=2');
  });

  it('counts a paused exercise as live', async () => {
    show({ drills: [drill(1, 'paused', 'Friday drill')] });
    expect(await screen.findByRole('link', { name: 'Live: 1, 1 paused' })).toHaveTextContent('Live1 paused1');
  });

  it('puts an exercise that blocks the range first, with its real state', async () => {
    show({ drills: [drill(1, 'cancelled', 'Old one', { environment_config: { provision_run_id: 3, cleanup_status: 'failed', cleanup_error: 'storage is busy' } }), drill(2, 'scheduled', 'Next', { environment_config: { provision_status: 'failed' } })] });
    expect(await screen.findByRole('heading', { name: 'Needs cleanup' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Go to cleanup' })).toHaveAttribute('href', '/exercises?drill=1');
    expect(screen.getByText(/storage is busy/)).toBeInTheDocument();
    expect(screen.getAllByText('Cleanup failed')).toHaveLength(2);
    expect(screen.getByText('Build failed')).toBeInTheDocument();
  });

  it('offers admins a new exercise when nothing is scheduled', async () => {
    show({});
    expect(await screen.findByText('Nothing scheduled')).toBeInTheDocument();
    expect(await screen.findAllByRole('button', { name: 'New exercise' })).toHaveLength(2);
  });

  it('does not offer operators what only admins may do', async () => {
    show({ role: 'leader' });
    expect(await screen.findByText('An admin has to create an exercise first.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'New exercise' })).not.toBeInTheDocument();
  });

  it('says when something could not be loaded instead of claiming there is nothing', async () => {
    show({ drills: 503, activity: 503, scenarios: 503 });
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('The exercises could not be loaded. The server had a problem.');
    expect(within(alert).getByRole('button', { name: 'Retry' })).toBeInTheDocument();
    expect(await screen.findByText('Recent activity could not be loaded. Trying again.')).toBeInTheDocument();
    expect(await screen.findAllByText('Not loaded')).toHaveLength(4);
    expect(screen.queryByText('Nothing scheduled')).not.toBeInTheDocument();
    expect(screen.queryByText('No exercises yet.')).not.toBeInTheDocument();
  });
});
