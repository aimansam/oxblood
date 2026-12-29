import { useQuery } from '@tanstack/react-query';
import { api, unwrap } from '@/api/client';
import { http } from '@/api/http';
import type { components } from '@/api/schema';
import { formatWhen } from '@/lib/utils';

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

/** "never signed in" or when; a sign-in in the past does not mean the player is online now. */
export const lastSignIn = (at: string | null | undefined) => (at ? `last signed in ${formatWhen(at)}` : 'never signed in');

export const participantName = (p: Participant) => p.username || p.sub || `User ${p.user_id}`;

export interface BulkCreateBody {
  names?: string[];
  side?: 'red' | 'blue';
  team_id?: number | null;
  rows?: { name: string; side: 'red' | 'blue'; team_id?: number | null }[];
}

export const teamsApi = {
  /** Accounts from a pasted list of names. Passwords come back once, in this response. */
  bulkCreate: (drillId: number, body: BulkCreateBody) =>
    http.post<{ players: CreatedPlayer[] }>(`/api/v2/drills/${drillId}/participants/bulk`, body),
  assign: (drillId: number, userId: number, role: 'red' | 'blue', teamId?: number) =>
    http.post<unknown>(`/api/v2/drills/${drillId}/participants`, { user_id: userId, role, ...(teamId !== undefined ? { team_id: teamId } : {}) }),
  /** For a player who forgot theirs: shown once, and replaced by the player at the next sign-in. */
  newPassword: (userId: number) => http.post<{ username: string; password: string }>(`/api/v2/players/${userId}/password`),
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
    refetchInterval: 10_000,
    queryFn: async () => {
      const path = { params: { path: { drill_id: drillId as number } } };
      const [people, candidates] = await Promise.all([
        api.GET('/api/v2/drills/{drill_id}/participants', path).then(unwrap),
        api.GET('/api/v2/drills/{drill_id}/roster-candidates', path).then(unwrap).catch(() => null),
      ]);
      return {
        participants: people.participants.filter(isEnrolled),
        candidates: candidates?.candidates ?? [],
        /** The roster is still worth showing when only the list of other accounts failed. */
        candidatesFailed: candidates === null,
      };
    },
  });
}
