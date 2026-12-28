import { useQuery } from '@tanstack/react-query';
import { api, unwrap } from './client';
import type { Drill } from './types';

export function useMe() {
  return useQuery({
    queryKey: ['me'],
    queryFn: async () => unwrap(await api.GET('/api/v1/me')),
    staleTime: 60_000,
    retry: false,
  });
}

/** The most exercises the API returns in one request. */
const DRILL_PAGE = 200;

/** Every exercise, however many there are: an old one can still be the live one. */
async function allDrills() {
  const byId = new Map<number, Drill>();
  for (let skip = 0; ; skip += DRILL_PAGE) {
    const { drills } = unwrap(await api.GET('/api/v2/drills', { params: { query: { skip, limit: DRILL_PAGE } } }));
    for (const d of drills) byId.set(d.id, d);
    if (drills.length < DRILL_PAGE) return [...byId.values()];
  }
}

/** Drills are polled: status changes (prepare/start/stop) happen outside this tab. */
export function useDrills() {
  return useQuery({
    queryKey: ['drills'],
    queryFn: allDrills,
    refetchInterval: 10_000,
  });
}

export function useScenarios() {
  return useQuery({
    queryKey: ['scenarios'],
    queryFn: async () => unwrap(await api.GET('/api/v1/scenarios')).items,
    staleTime: 5 * 60_000,
  });
}

/** Scenario catalog including specs (needed by the wizard and Organizations). */
export function useScenarioCatalog() {
  return useQuery({
    queryKey: ['scenarios', 'catalog'],
    queryFn: async () => unwrap(await api.GET('/api/v1/scenarios', { params: { query: { include_run_count: true } } })).items,
    staleTime: 60_000,
  });
}

/** Which installed scenarios can be played now. Asks Proxmox, so it answers later than the catalog. */
export function useScenarioReadiness() {
  return useQuery({
    queryKey: ['scenarios', 'readiness'],
    queryFn: async () => unwrap(await api.GET('/api/v1/scenarios/readiness')).items,
    staleTime: 30_000,
  });
}

/** What happened lately across all exercises. */
export function useActivity(limit: number) {
  return useQuery({
    queryKey: ['activity', limit],
    queryFn: async () => unwrap(await api.GET('/api/v2/drills/activity', { params: { query: { limit } } })).items,
    refetchInterval: 15_000,
  });
}

/** Whether Proxmox answers and how many range machines run. Operators may read it too. */
export function useRangeStatus() {
  return useQuery({
    queryKey: ['range-status'],
    queryFn: async () => unwrap(await api.GET('/api/v2/drills/range-status')),
    refetchInterval: 30_000,
  });
}

/** The range is shared: only one exercise can hold it at a time. */
export function useEnvironmentLock() {
  return useQuery({
    queryKey: ['environment-lock'],
    queryFn: async () => unwrap(await api.GET('/api/v2/drills/environment-lock')),
    refetchInterval: 15_000,
  });
}
