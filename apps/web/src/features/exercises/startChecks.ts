import { useQuery } from '@tanstack/react-query';
import { api, unwrap } from '@/api/client';

export interface RangeCheck {
  id?: string | null;
  label: string;
  state: string;
  detail?: string | null;
  required?: boolean;
}

/** The id of the "both sides have players" check; every other required check is about the range itself. */
export const ROSTER_CHECK = 'mission-roster';

/** The checks the server will refuse Start on. */
export const startBlockers = <T extends RangeCheck>(checks: T[] | undefined): T[] => (checks ?? []).filter((c) => c.required && c.state !== 'ready');

/** The range checks the server enforces on Start, kept fresh so the reason shows before the click. */
export function useStartChecks(drillId: number | null, enabled: boolean) {
  return useQuery({
    queryKey: ['range-health', drillId, 'card'],
    enabled: enabled && drillId !== null,
    refetchInterval: 10_000,
    queryFn: async () => unwrap(await api.GET('/api/v2/drills/{drill_id}/range-health', { params: { path: { drill_id: drillId as number } } })),
  });
}
