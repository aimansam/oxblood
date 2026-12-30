import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { api, unwrap } from '@/api/client';
import { http } from '@/api/http';
import type { components } from '@/api/schema';

export type Team = components['schemas']['TeamOut'];
export type Round = components['schemas']['RoundOut'];
export type Scoreboard = components['schemas']['ScoreboardOut'];
export type MyTeam = components['schemas']['MyTeamOut'];

const base = (drillId: number) => `/api/v2/drills/${drillId}`;

export const competitionApi = {
  createTeams: (drillId: number, count = 4) => http.post<{ teams: Team[] }>(`${base(drillId)}/teams`, { count }),
  /** Back to plain Red against Blue; only before the exercise starts. */
  removeTeams: (drillId: number) => http.delete<unknown>(`${base(drillId)}/teams`),
  renameTeam: (drillId: number, teamId: number, name: string) => http.put<unknown>(`${base(drillId)}/teams/${teamId}`, { name }),
  assign: (drillId: number, teamId: number, userId: number) => http.put<unknown>(`${base(drillId)}/teams/${teamId}/members/${userId}`),
  unassign: (drillId: number, teamId: number, userId: number) => http.delete<unknown>(`${base(drillId)}/teams/${teamId}/members/${userId}`),
  setCaptain: (drillId: number, teamId: number, userId: number) => http.put<unknown>(`${base(drillId)}/teams/${teamId}/captain`, { user_id: userId }),
  setMatchMode: (drillId: number, mode: 'shared' | 'separate') => http.put<{ mode: string; matches: number }>(`${base(drillId)}/matches`, { mode }),
  planRounds: (drillId: number, rounds = 2) => http.post<{ rounds: Round[] }>(`${base(drillId)}/rounds/plan`, { rounds }),
  startRound: (drillId: number, n: number) => http.post<Round & { flag_rotation?: FlagRotation }>(`${base(drillId)}/rounds/${n}/start`),
  finishRound: (drillId: number, n: number) => http.post<Round>(`${base(drillId)}/rounds/${n}/finish`),
  rotateFlags: (drillId: number, n: number) => http.post<FlagRotation>(`${base(drillId)}/rounds/${n}/rotate-flags`),
  resetRange: (drillId: number) => http.post<{ status: string }>(`${base(drillId)}/range/reset`),
  freeze: (drillId: number, n: number, at: string | null) => http.put<Round>(`${base(drillId)}/rounds/${n}/freeze`, { freeze_at: at }),
  undoScore: (drillId: number, eventId: number) => http.post<{ id: number }>(`${base(drillId)}/score-events/${eventId}/undo`),
  scoreEvent: (drillId: number, body: { team_id: number; points: number; reason: string; kind: string }) =>
    http.post<{ id: number }>(`${base(drillId)}/score-events`, body),
  enableReport: (drillId: number, enabled: boolean) => http.post<{ enabled: boolean }>(`${base(drillId)}/report/enable`, { enabled }),
  markReport: (drillId: number, reportId: number, marks: Record<string, { score: number; reason: string }>) =>
    http.post<{ id: number; points: number; status: string }>(`${base(drillId)}/reports/${reportId}/mark`, { marks }),
};

export const useTeams = (drillId: number | null) =>
  useQuery({
    queryKey: ['teams', drillId],
    enabled: drillId !== null,
    refetchInterval: 10_000,
    queryFn: async () => api.GET('/api/v2/drills/{drill_id}/teams', { params: { path: { drill_id: drillId as number } } }).then(unwrap),
    select: (data) => data.teams,
  });

/** "shared": one range for every team. "separate": one range copy per match (teams are paired). */
export const useMatchMode = (drillId: number | null) =>
  useQuery({
    queryKey: ['teams', drillId],
    enabled: drillId !== null,
    queryFn: async () => api.GET('/api/v2/drills/{drill_id}/teams', { params: { path: { drill_id: drillId as number } } }).then(unwrap),
    select: (data) => (data.match_mode === 'separate' ? 'separate' : 'shared') as 'shared' | 'separate',
  });

export const useRounds = (drillId: number | null) =>
  useQuery({
    queryKey: ['rounds', drillId],
    enabled: drillId !== null,
    refetchInterval: 5_000,
    queryFn: async () => api.GET('/api/v2/drills/{drill_id}/rounds', { params: { path: { drill_id: drillId as number } } }).then(unwrap),
    select: (data) => data.rounds,
  });

export interface FlagRotation {
  round: number;
  status: 'rotated' | 'partial' | 'failed' | 'skipped';
  rotated: string[];
  failed: { flag: string; error: string }[];
  /** Failed flags that nobody can score until they are planted: the machine holds another value. */
  lost?: string[];
  detail?: string;
}

export interface RangeReset {
  status: 'resetting' | 'ready' | 'failed';
  error: string | null;
  at: string;
}

export const useFlagRotation = (drillId: number | null) =>
  useQuery({
    queryKey: ['rounds', drillId],
    enabled: drillId !== null,
    refetchInterval: 5_000,
    queryFn: async () => api.GET('/api/v2/drills/{drill_id}/rounds', { params: { path: { drill_id: drillId as number } } }).then(unwrap),
    select: (data) => (data.flag_rotation ?? null) as FlagRotation | null,
  });

/** Same cached request as useRounds; the reset state rides along with the schedule. */
export const useRangeReset = (drillId: number | null) =>
  useQuery({
    queryKey: ['rounds', drillId],
    enabled: drillId !== null,
    refetchInterval: 5_000,
    queryFn: async () => api.GET('/api/v2/drills/{drill_id}/rounds', { params: { path: { drill_id: drillId as number } } }).then(unwrap),
    select: (data) => (data.range_reset ?? null) as RangeReset | null,
  });

/**
 * Polled: the board is the thing everyone watches during a round.
 * `asPlayer`: what the players see, so a freeze also holds for a referee.
 */
export const useScoreboard = (drillId: number | null, { asPlayer = false, enabled = true } = {}) =>
  useQuery({
    queryKey: ['scoreboard', drillId, ...(asPlayer ? ['as-player'] : [])],
    enabled: drillId !== null && enabled,
    refetchInterval: 5_000,
    queryFn: async () => api.GET('/api/v2/drills/{drill_id}/scoreboard', { params: { path: { drill_id: drillId as number }, query: asPlayer ? { as_player: true } : {} } }).then(unwrap),
  });

export const useMyTeam = (drillId: number | null) =>
  useQuery({
    queryKey: ['my-team', drillId],
    enabled: drillId !== null,
    refetchInterval: 5_000,
    queryFn: async () => api.GET('/api/v2/drills/{drill_id}/my-team', { params: { path: { drill_id: drillId as number } } }).then(unwrap),
  });

export interface ScoreEvent {
  id: number;
  round_id: number | null;
  team_id: number | null;
  player: string | null;
  kind: string;
  points: number;
  reason: string;
  created_by: string | null;
  created_at: string | null;
  undone: boolean;
  can_undo: boolean;
}

export interface RefReportPart {
  key: string;
  title: string;
  help: string;
}

export interface RefReport {
  id: number;
  team_id: number | null;
  team: string | null;
  round: string | null;
  status: string;
  /** Sent in, or the time to write is over. */
  can_mark: boolean;
  parts: RefReportPart[];
  answers: Record<string, string>;
  marks: Record<string, { score?: number; reason?: string }>;
  points: number;
  submitted_at: string | null;
  marked_by: string | null;
}

/** Every Blue incident report in the exercise, for the operator to read and mark. */
export const useReports = (drillId: number) =>
  useQuery({
    queryKey: ['reports', drillId],
    refetchInterval: 10_000,
    queryFn: () => http.get<RefReport[]>(`${base(drillId)}/reports`),
  });

/** The latest changes, newest first, with the number there are in all. */
export const useScoreEvents = (drillId: number, limit: number) =>
  useQuery({
    queryKey: ['score-events', drillId, limit],
    refetchInterval: 8_000,
    placeholderData: keepPreviousData,
    queryFn: () => http.get<{ events: ScoreEvent[]; total: number }>(`${base(drillId)}/score-events?limit=${limit}`),
  });

/** Seconds a round has run at `now`, from an answer fetched at `fetchedAt`. The clock stops in a pause. */
export const roundSeconds = (round: Round, fetchedAt: number, now: number): number =>
  (round.played_seconds ?? 0) + (round.clock_running ? Math.max(0, (now - fetchedAt) / 1000) : 0);

/** Whether players see an old scoreboard right now. */
export const isFrozen = (round: { status: string; freeze_at?: string | null }, now: number) => round.status === 'active' && !!round.freeze_at && new Date(round.freeze_at).getTime() <= now;

export const players = (n: number) => `${n} player${n === 1 ? '' : 's'}`;

/** "Round 1: Alpha, Bravo red / Charlie, Delta blue" for the schedule list. */
export function describeAssignments(round: Round, teams: Team[]): { red: string[]; blue: string[] } {
  const out: { red: string[]; blue: string[] } = { red: [], blue: [] };
  for (const team of teams) {
    const side = (round.assignments?.[String(team.id)] as { side?: string } | undefined)?.side;
    if (side === 'red' || side === 'blue') out[side].push(team.name);
  }
  return out;
}

/** The round players are in right now, if any. */
export const activeRound = (rounds: Round[] | undefined) => rounds?.find((r) => r.status === 'active');

/** The side each team plays in the reference round: running round, else next pending, else last/default. */
export function teamSides(teams: Team[], rounds: Round[] | undefined): Record<number, 'red' | 'blue'> {
  const reference =
    rounds?.find((r) => r.status === 'active') ??
    rounds?.find((r) => r.status === 'pending') ??
    rounds?.[rounds.length - 1];
  return Object.fromEntries(
    teams.map((team, i) => {
      const side = (reference?.assignments?.[String(team.id)] as { side?: string } | undefined)?.side;
      return [team.id, side === 'red' || side === 'blue' ? side : i < teams.length / 2 ? 'red' : 'blue'];
    }),
  );
}
