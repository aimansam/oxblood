import { useQuery } from '@tanstack/react-query';
import { api, unwrap } from '@/api/client';
import type { components } from '@/api/schema';

export type Timeline = components['schemas']['TimelineOut'];

/** The attack timeline from Blue's findings. The server holds it back until the last round is over. */
export const useTimeline = (drillId: number, enabled: boolean) =>
  useQuery({
    queryKey: ['timeline', drillId],
    enabled,
    queryFn: async () => unwrap(await api.GET('/api/v2/drills/{drill_id}/timeline', { params: { path: { drill_id: drillId } } })),
  });
