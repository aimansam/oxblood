import { useQuery } from '@tanstack/react-query';
import { api, unwrap } from '@/api/client';
import { ApiError } from '@/api/errors';
import type { components } from '@/api/schema';

export type ReportRow = components['schemas']['ReportOut'];
export type Result = components['schemas']['ReportResultOut'];
export type Report = components['schemas']['QualityOut'];

export const useReports = () =>
  useQuery({
    queryKey: ['reports'],
    queryFn: async () => unwrap(await api.GET('/api/v2/reports')).reports,
  });

export const isFinished = (status: string) => status === 'completed' || status === 'cancelled';

export const notFound = (error: unknown) => error instanceof ApiError && error.status === 404;

/** A finished exercise does not change, so only one that still runs is asked about again. */
export const useReport = (drillId: number) =>
  useQuery({
    queryKey: ['quality', drillId],
    queryFn: async () => unwrap(await api.GET('/api/v2/drills/{drill_id}/quality', { params: { path: { drill_id: drillId } } })),
    refetchInterval: ({ state }) => (state.data && !isFinished(state.data.drill.status) ? 10_000 : false),
    retry: (failures, error) => failures < 1 && !notFound(error),
  });
