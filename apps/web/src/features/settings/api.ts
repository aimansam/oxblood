import { useQuery } from '@tanstack/react-query';
import { api, unwrap } from '@/api/client';
import { http } from '@/api/http';
import type { components } from '@/api/schema';
import type { PveConfigResponse } from '@/api/types';

export type UserRow = components['schemas']['UserPublic'];

export interface PveConfig extends PveConfigResponse {
  host?: string;
  user?: string;
  port?: number;
  token_id?: string;
  token_secret?: string;
  verify_ssl?: boolean;
  source?: string;
  /** Where the server's own configuration file points to. Empty: nowhere. */
  env_host?: string;
}
export interface PveConfigInput {
  host: string;
  port: number;
  node: string;
  user: string;
  token_id: string;
  token_secret: string;
  clone_storage: string;
  seed_snippet_storage: string;
  verify_ssl: boolean;
}
export interface BridgeResult {
  ok: boolean;
  added: string[];
  already_present: string[];
  node: string | null;
}
export interface Orphan {
  source?: string;
  asset_id?: number;
  pve_vmid?: number | null;
  pve_node?: string | null;
  pve_name?: string | null;
  role?: string;
  reason?: string | null;
  age_seconds?: number;
}
export interface CleanupResult {
  destroyed?: number;
  failed?: { pve_vmid?: number | null; error?: string }[];
}

export const adminApi = {
  savePve: (input: PveConfigInput) => http.post<unknown>('/api/v1/admin/pve-config', input),
  revertPve: () => http.delete<unknown>('/api/v1/admin/pve-config'),
  createUser: async (sub: string, password: string, role: string) => unwrap(await api.POST('/api/v1/auth/users', { body: { sub, password, role } })),
  updateUser: async (sub: string, body: { new_sub?: string; role?: string; disabled?: boolean }) => unwrap(await api.PATCH('/api/v1/auth/users/{sub}', { params: { path: { sub } }, body })),
  deleteUser: (sub: string) => http.delete<unknown>(`/api/v1/auth/users/${encodeURIComponent(sub)}`),
  setupBridges: (dryRun: boolean) => http.post<BridgeResult>('/api/v1/admin/pve-setup-bridges', { dry_run: dryRun }),
  cleanupOrphans: (machines: Orphan[]) =>
    http.post<CleanupResult>('/api/v1/admin/assets/cleanup', {
      grace_minutes: 5,
      asset_ids: machines.filter((m) => m.source !== 'pve_unused' && m.asset_id).map((m) => m.asset_id),
      pve_vms: machines.filter((m) => m.source === 'pve_unused' && m.pve_vmid && m.pve_node).map((m) => ({ vmid: m.pve_vmid, node: m.pve_node })),
    }),
};

export const usePveConfig = () => useQuery({ queryKey: ['pve-config'], queryFn: () => http.get<PveConfig>('/api/v1/admin/pve-config'), retry: false });
export const useWifi = () => useQuery({ queryKey: ['wifi-ap'], queryFn: async () => unwrap(await api.GET('/api/v1/admin/wifi-ap')), retry: false });
export const useUsers = () => useQuery({ queryKey: ['users'], queryFn: async () => unwrap(await api.GET('/api/v1/auth/users')), retry: false });
export const useOrphans = () => useQuery({ queryKey: ['orphans'], queryFn: async () => (await http.get<{ items?: Orphan[] }>('/api/v1/admin/assets/orphans?grace_minutes=5')).items ?? [], retry: false });

/** Throws when the server does not answer, so that "not checked yet" and "not answering" stay apart. */
export const useHealth = () =>
  useQuery({
    queryKey: ['health'],
    queryFn: async () => {
      const [health, ready] = await Promise.all([http.get<{ version: string }>('/api/healthz'), http.get<{ checks: Record<string, string> }>('/api/readyz')]);
      return { version: health.version, database: ready.checks.postgres === 'ok' };
    },
    retry: false,
    refetchInterval: 30_000,
  });

const ROLES: Record<string, string> = { admin: 'Admin', leader: 'Operator', red: 'Red player', blue: 'Blue player' };
export const ROLE_OPTIONS = Object.entries(ROLES);
export const roleLabel = (role: string) => ROLES[role] ?? role;

export type Group = 'all' | 'staff' | 'players' | 'temporary';
const ORDER = Object.keys(ROLES);

/** Admins and leaders first, accounts made for one exercise last. Search looks at the name and that exercise. */
export function filterUsers(users: UserRow[], query: string, group: Group): UserRow[] {
  const q = query.trim().toLowerCase();
  const inGroup = (u: UserRow) => {
    if (group === 'all') return true;
    if (group === 'temporary') return Boolean(u.temporary_for);
    const staff = u.role === 'admin' || u.role === 'leader';
    return group === 'staff' ? staff : !staff && !u.temporary_for;
  };
  return users
    .filter((u) => inGroup(u) && `${u.sub} ${u.temporary_for ?? ''}`.toLowerCase().includes(q))
    .sort((a, b) => Number(Boolean(a.temporary_for)) - Number(Boolean(b.temporary_for)) || ORDER.indexOf(a.role) - ORDER.indexOf(b.role) || a.sub.localeCompare(b.sub));
}

/** The saved secret belongs to one token on one host: another one needs its secret typed. */
export function needsSecret(saved: PveConfig, form: PveConfigInput): boolean {
  const address = (host: string | undefined, port: number | undefined) => `${(host ?? '').trim().toLowerCase().replace(/^\w+:\/\//, '').replace(/\/+$/, '')}:${port || 8006}`;
  return !saved.token_secret || address(saved.host, saved.port) !== address(form.host, form.port) || (saved.token_id ?? '').trim() !== form.token_id.trim();
}

/** "5m", "2h 10m", "3 days": how long an unused machine has been there. */
export function formatDuration(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds <= 0) return '0m';
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  if (h >= 48) return `${Math.floor(h / 24)} days`;
  if (h === 0) return `${Math.max(1, m)}m`;
  return m ? `${h}h ${m}m` : `${h}h`;
}
