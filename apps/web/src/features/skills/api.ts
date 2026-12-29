import { useQuery } from '@tanstack/react-query';
import { api, unwrap } from '@/api/client';
import { ApiError } from '@/api/errors';
import { http } from '@/api/http';
import type { components } from '@/api/schema';

export type Position = components['schemas']['PositionOut'];
export type SkillRecord = components['schemas']['PlayerSkillsOut'];
export type Job = SkillRecord['jobs'][number];
export type Trains = components['schemas']['TrainsOut'];

/** One capture of a team, and who can have worked on it. */
export interface Capture {
  flag_id: number;
  round_id: number;
  team_id: number;
  members: { user_id: number; name: string; ticked: boolean }[];
}

/** What a correct flag adds to the skill record. A team is also asked who worked on it. */
export interface Learned {
  skills: string[];
  ask?: Capture;
}

export const saveWorkers = (drillId: number, { flag_id, round_id, team_id }: Capture, user_ids: number[]) =>
  http.put<unknown>(`/api/v2/drills/${drillId}/skills/workers`, { flag_id, round_id, team_id, user_ids });

export const savePositions = (drillId: number, teamId: number, userId: number, positions: string[]) =>
  http.put<{ positions: string[] }>(`/api/v2/drills/${drillId}/teams/${teamId}/members/${userId}/positions`, { positions });

export const fillPositions = (drillId: number) => http.post<{ changed: number }>(`/api/v2/drills/${drillId}/positions/fill`);

/** The five positions. They come with the app, so they are asked for once. */
export const usePositions = () =>
  useQuery({
    queryKey: ['positions'],
    staleTime: Infinity,
    queryFn: async () => unwrap(await api.GET('/api/v2/skills/positions')).positions,
  });

const retry = (failures: number, error: Error) => failures < 1 && !(error instanceof ApiError && error.status === 404);

export const useMySkills = () =>
  useQuery({
    queryKey: ['skills', 'mine'],
    retry,
    queryFn: async () => unwrap(await api.GET('/api/v2/skills/mine')),
  });

export const usePlayerSkills = (userId: number) =>
  useQuery({
    queryKey: ['skills', userId],
    retry,
    queryFn: async () => unwrap(await api.GET('/api/v2/skills/players/{user_id}', { params: { path: { user_id: userId } } })),
  });
