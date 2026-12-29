import { useQuery } from '@tanstack/react-query';
import { api, unwrap } from '@/api/client';
import type { components } from '@/api/schema';
import type { Tone } from '@/components/StatusChip';

export type Infrastructure = components['schemas']['InfrastructureOut'];
export type Machine = components['schemas']['MachineOut'];

export const useInfrastructure = () =>
  useQuery({
    queryKey: ['infrastructure'],
    queryFn: async () => unwrap(await api.GET('/api/v2/infrastructure')),
    retry: false,
    refetchInterval: 30_000,
  });

export const PROXMOX: Record<Infrastructure['proxmox'], { label: string; help: string }> = {
  connected: { label: 'Connected', help: '' },
  not_set_up: { label: 'Not set up', help: 'OxBlood is not connected to Proxmox yet, so no range can be built.' },
  refused: { label: 'Refused', help: 'Proxmox answered but refused the account OxBlood uses.' },
  unreachable: { label: 'Not answering', help: 'Proxmox did not answer. Check that the host is on and connected to the network.' },
};

const STATUS: Record<string, { label: string; tone: Tone }> = {
  running: { label: 'Running', tone: 'success' },
  stopped: { label: 'Off', tone: 'neutral' },
  paused: { label: 'Paused', tone: 'info' },
  suspended: { label: 'Paused', tone: 'info' },
  missing: { label: 'Missing', tone: 'danger' },
};
export const machineStatus = (status: string) => STATUS[status] ?? { label: status, tone: 'warning' as Tone };

/** 40000000000 -> "37 GB". Counted the way Proxmox shows it (1 GB = 1024 MB). */
export function gigabytes(bytes: number): string {
  const gb = bytes / 1024 ** 3;
  return `${gb >= 10 ? Math.round(gb).toLocaleString() : gb.toFixed(1)} GB`;
}

export const percent = (share: number) => `${Math.round(share * 100)}%`;

const HOLDS: Record<string, string> = { images: 'machine disks', rootdir: 'containers', iso: 'installation discs', vztmpl: 'container templates', backup: 'backups', snippets: 'setup files', import: 'imports' };
export const storageHolds = (holds: string[]) => holds.map((h) => HOLDS[h] ?? h).join(', ');

export type SortKey = 'name' | 'used_for' | 'status' | 'cpu' | 'memory';
export interface Sort {
  key: SortKey;
  down: boolean;
}

const VALUE: Record<SortKey, (m: Machine) => string | number | null> = {
  name: (m) => m.name,
  used_for: (m) => m.used_for?.title ?? null,
  status: (m) => machineStatus(m.status).label,
  cpu: (m) => (m.status === 'running' ? m.cpu : null),
  memory: (m) => (m.status === 'running' ? m.memory_used : null),
};

/** Machines without a value stay at the end, whichever way the list is sorted. */
export function sortMachines(machines: Machine[], { key, down }: Sort): Machine[] {
  return [...machines].sort((a, b) => {
    const [x, y] = [VALUE[key](a), VALUE[key](b)];
    if (x === null || y === null) return x === y ? a.vmid - b.vmid : x === null ? 1 : -1;
    const order = typeof x === 'number' && typeof y === 'number' ? x - y : String(x).localeCompare(String(y), undefined, { numeric: true });
    return (down ? -order : order) || a.vmid - b.vmid;
  });
}

export function findMachines(machines: Machine[], text: string): Machine[] {
  const words = text.toLowerCase().split(/\s+/).filter(Boolean);
  return machines.filter((m) => {
    const all = [m.name, m.vmid, m.used_for?.title, m.node, machineStatus(m.status).label].join(' ').toLowerCase();
    return words.every((w) => all.includes(w));
  });
}
