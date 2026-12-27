import { useQuery } from '@tanstack/react-query';
import { api, unwrap } from '@/api/client';
import { http } from '@/api/http';
import type { components } from '@/api/schema';

export type Participant = components['schemas']['ParticipantOut'];
export type Candidate = components['schemas']['CandidateOut'];

export interface CreatedPlayer {
  name: string;
  username: string;
  password: string;
  role: 'red' | 'blue';
  team_id: number | null;
  /** The generated password must be replaced at first sign-in. */
  must_change_password?: boolean;
}

export const participantName = (p: Participant) => p.username || p.sub || `User ${p.user_id}`;

export interface BulkCreateBody {
  names?: string[];
  side?: 'red' | 'blue';
  team_id?: number | null;
  rows?: { name: string; side: 'red' | 'blue'; team_id?: number | null }[];
}

export const teamsApi = {
  /** Accounts from a pasted list of names. Passwords come back once, in this response. Admin only. */
  bulkCreate: (drillId: number, body: BulkCreateBody) =>
    http.post<{ players: CreatedPlayer[] }>(`/api/v2/drills/${drillId}/participants/bulk`, body),
  assign: (drillId: number, userId: number, role: 'red' | 'blue', teamId?: number) =>
    http.post<unknown>(`/api/v2/drills/${drillId}/participants`, { user_id: userId, role, ...(teamId !== undefined ? { team_id: teamId } : {}) }),
  remove: (drillId: number, userId: number) => http.delete<unknown>(`/api/v2/drills/${drillId}/participants/${userId}`),
};

/** Removed and departed players stay in the table but are not in the exercise any more. */
const isEnrolled = (p: Participant) => !['removed', 'left'].includes(String(p.status ?? '').toLowerCase());

/** Only the enrolled players, kept fresh for the live map. Refreshed with the roster (same key prefix). */
export function usePlayers(drillId: number) {
  return useQuery({
    queryKey: ['roster', drillId, 'players'],
    refetchInterval: 10_000,
    queryFn: async () => api.GET('/api/v2/drills/{drill_id}/participants', { params: { path: { drill_id: drillId } } }).then(unwrap),
    select: (data) => data.participants.filter(isEnrolled),
  });
}

export function useRoster(drillId: number | null) {
  return useQuery({
    queryKey: ['roster', drillId],
    enabled: drillId !== null,
    queryFn: async () => {
      const path = { params: { path: { drill_id: drillId as number } } };
      const [people, candidates] = await Promise.all([
        api.GET('/api/v2/drills/{drill_id}/participants', path).then(unwrap),
        api.GET('/api/v2/drills/{drill_id}/roster-candidates', path).then(unwrap).catch(() => ({ candidates: [] as Candidate[] })),
      ]);
      return {
        participants: people.participants.filter(isEnrolled),
        candidates: candidates.candidates,
      };
    },
  });
}
