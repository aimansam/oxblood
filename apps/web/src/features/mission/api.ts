import { useQuery } from '@tanstack/react-query';
import { api, unwrap } from '@/api/client';
import type { components } from '@/api/schema';

export type Mission = components['schemas']['MissionOut'];

/** The player's own exercises. Polled, so the page follows when the referee acts. */
export const useMyMissions = () =>
  useQuery({
    queryKey: ['my-missions'],
    refetchInterval: 5_000,
    queryFn: async () => api.GET('/api/v2/drills/mine').then(unwrap),
  });
