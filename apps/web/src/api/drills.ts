import { api, unwrap } from './client';
import { http } from './http';
import type { Drill, DrillStatus } from './types';

// Drill commands. Paths match the FastAPI routers in apps/api/app/routers/drills_v2.
export interface DrillInput {
  title: string;
  description?: string | null;
  drill_type: string;
  duration_limit_minutes?: number | null;
  max_participants?: number | null;
  scenario_id?: number | null;
}

export const drillsApi = {
  create: (input: DrillInput) => http.post<{ drill_id: number }>('/api/v2/drills', input),
  update: (id: number, patch: Partial<DrillInput>) => http.put<unknown>(`/api/v2/drills/${id}`, patch),
  remove: (id: number) => http.delete<unknown>(`/api/v2/drills/${id}`),
  prepare: (id: number) => http.post<{ provision_status?: string; message?: string }>(`/api/v2/drills/${id}/prepare`),
  start: (id: number) => http.post<unknown>(`/api/v2/drills/${id}/start`),
  pause: (id: number) => http.post<unknown>(`/api/v2/drills/${id}/pause`),
  resume: (id: number) => http.post<unknown>(`/api/v2/drills/${id}/resume`),
  /** Also retries the cleanup of a finished exercise whose machines could not be removed. */
  stop: (id: number) => http.post<{ cleanup_status?: string | null }>(`/api/v2/drills/${id}/stop`),
  status: async (id: number): Promise<DrillStatus> => unwrap(await api.GET('/api/v2/drills/{drill_id}/status', { params: { path: { drill_id: id } } })),
  get: (id: number) => http.get<Drill>(`/api/v2/drills/${id}`),
  /** Copies the setup (details, format, teams, rounds), not the players or results. */
  duplicate: (id: number) => http.post<{ drill_id: number }>(`/api/v2/drills/${id}/duplicate`),
};
