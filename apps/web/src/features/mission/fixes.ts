import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, unwrap } from '@/api/client';
import type { components } from '@/api/schema';

export type Fix = components['schemas']['FixOut'];

/** The server's reply to one "Check my fix". The endpoint has no response model, so it is typed here. */
export interface CheckResult {
  passed: boolean;
  ran: boolean;
  awarded: boolean;
  already: boolean;
  points_earned: number;
  first_blood_bonus: number;
  detail?: string | null;
}

/** The Blue fixes for one exercise, with this team's status and whether fixing is open yet. */
export const useFixes = (drillId: number, enabled: boolean) =>
  useQuery({
    queryKey: ['fixes', drillId],
    enabled,
    refetchInterval: 15_000,
    queryFn: async () => unwrap(await api.GET('/api/v2/drills/{drill_id}/fixes', { params: { path: { drill_id: drillId } } })),
  });

/** Run one fix's check; refreshes the list and the mission (points and skills change). */
export const useCheckFix = (drillId: number) => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({ fixId }: { fixId: number }) =>
      unwrap(
        await api.POST('/api/v2/drills/{drill_id}/fixes/{fix_id}/check', {
          params: { path: { drill_id: drillId, fix_id: fixId } },
        }),
      ) as CheckResult,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['fixes', drillId] });
      void queryClient.invalidateQueries({ queryKey: ['my-missions'] });
    },
  });
};
