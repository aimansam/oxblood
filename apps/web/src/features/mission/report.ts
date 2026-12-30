import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, unwrap } from '@/api/client';
import type { components } from '@/api/schema';

export type Report = components['schemas']['BlueReportOut'];

/** This Blue team's incident report: its parts, saved text, prefilled times and marks so far. */
export const useReport = (drillId: number, enabled: boolean) =>
  useQuery({
    queryKey: ['report', drillId],
    enabled,
    refetchInterval: 20_000,
    queryFn: async () => unwrap(await api.GET('/api/v2/drills/{drill_id}/report', { params: { path: { drill_id: drillId } } })),
  });

/** Save the team's draft, or submit it for marking; refreshes the report and the mission. */
export const useWriteReport = (drillId: number) => {
  const queryClient = useQueryClient();
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ['report', drillId] });
    void queryClient.invalidateQueries({ queryKey: ['my-missions'] });
  };
  const save = useMutation({
    mutationFn: async (answers: Record<string, string>) =>
      unwrap(await api.PUT('/api/v2/drills/{drill_id}/report', { params: { path: { drill_id: drillId } }, body: { answers } })),
    onSuccess: refresh,
  });
  const submit = useMutation({
    mutationFn: async (answers: Record<string, string>) =>
      unwrap(await api.POST('/api/v2/drills/{drill_id}/report/submit', { params: { path: { drill_id: drillId } }, body: { answers } })),
    onSuccess: refresh,
  });
  return { save, submit };
};
