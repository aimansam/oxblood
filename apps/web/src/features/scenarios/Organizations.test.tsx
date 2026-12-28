import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { WizardProvider } from '../wizard/WizardProvider';
import { OrganizationDetail } from './OrganizationDetail';
import { OrganizationsPage } from './OrganizationsPage';
import { followJob } from './useScenarioJob';

afterEach(() => vi.unstubAllGlobals());

const bank = { id: 1, name: 'bank', title: 'Bank', organization: 'Bank', version: 3, difficulty: 'advanced', duration_min: 120, vulnerabilities: [], spec: { spec: { assets: [{ role: 'dc01', vm_name: 'DC01', template: 'tpl-win2022' }] } } };
const states = { ready: { items: [{ name: 'bank', status: 'ready', detail: null }] }, jobs: { items: [] as object[] } };

const show = (path: string, role: string, { catalog = 200, jobs = states.jobs }: { catalog?: number; jobs?: object } = {}) => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: Request | string) => {
      const { pathname } = new URL(typeof input === 'string' ? input : input.url, 'http://x');
      const answers: Record<string, [number, object]> = {
        '/api/v1/me': [200, { sub: 'x', role }],
        '/api/v1/scenarios': [catalog, catalog === 200 ? { items: [bank], total: 1 } : { detail: 'database is restarting' }],
        '/api/v1/scenarios/readiness': [200, states.ready],
        '/api/v1/admin/progress': [200, jobs],
        '/api/v2/drills/environment-lock': [200, { available: false, drill_id: 7 }],
        '/api/v2/drills': [200, { drills: [{ id: 7, title: 'Friday Cyber League', status: 'active' }] }],
      };
      const [status, body] = answers[pathname] ?? [404, {}];
      return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
    }),
  );
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[path]}>
        <WizardProvider>
          <Routes>
            <Route path="/organizations" element={<OrganizationsPage />} />
            <Route path="/organizations/:id" element={<OrganizationDetail />} />
          </Routes>
        </WizardProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
};

it('offers operators nothing the server would refuse', async () => {
  show('/organizations/1', 'leader');
  expect(await screen.findByText('Ready')).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: 'Create exercise' })).toBeNull();
});

it('names the exercise that holds the range, and lets an admin create one', async () => {
  show('/organizations/1', 'admin');
  expect(await screen.findByRole('button', { name: 'Create exercise' })).toBeInTheDocument();
  expect(await screen.findByRole('link', { name: 'Friday Cyber League' })).toHaveAttribute('href', '/exercises?drill=7');
  expect(screen.getByText('Advanced · 2 h · version 3')).toBeInTheDocument();
});

it.each(['/organizations', '/organizations/1'])('says a failed load is a failure, on %s', async (path) => {
  show(path, 'admin', { catalog: 503 });
  expect(await screen.findByRole('alert')).toHaveTextContent('could not be loaded. database is restarting');
  expect(screen.queryByText(/not installed|No organizations/)).toBeNull();
});

it('tells an uninstalled organization from a failure', async () => {
  show('/organizations/9', 'leader');
  expect(await screen.findByText('This organization is not installed')).toBeInTheDocument();
});

it('shows a job that was started before this page was opened', async () => {
  const job = { _kind: 'scenario', job_id: 'a', scenario: 'hospital', title: 'Hospital', action: 'install', status: 'running', message: 'Building and saving 7 machines…' };
  show('/organizations', 'admin', { jobs: { items: [job] } });
  expect(await screen.findByText('Installing Hospital.')).toBeInTheDocument();
});

it('searches by what people can read', async () => {
  show('/organizations', 'leader');
  const box = await screen.findByLabelText('Find an organization');
  fireEvent.change(box, { target: { value: 'assets' } });
  expect(screen.getByText('No organizations match your search')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Clear search' }));
  expect(screen.getByRole('link', { name: /Bank/ })).toBeInTheDocument();
});

it('follows a running job, keeps its result, and notices a server restart', () => {
  const going = { job_id: 'a', scenario: 'bank', status: 'running' as const };
  expect(followJob(null, [])).toBeNull();
  expect(followJob(null, [going])).toBe(going);
  expect(followJob(going, [{ ...going, status: 'done' }])?.status).toBe('done');
  expect(followJob(going, [])).toMatchObject({ status: 'error', message: expect.stringContaining('restarted') });
  expect(followJob(null, [{ ...going, status: 'done' }])).toBeNull();
});
