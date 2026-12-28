import { http } from '@/api/http';
import type { Tone } from '@/components/StatusChip';

export type ScenarioInstallStatus = 'ready' | 'available' | 'update_available' | 'needs_templates' | 'needs_baselines' | 'unknown';

export interface ScenarioTemplateState {
  required: string[];
  missing: string[];
  bakeable: string[];
  manual: string[];
  ready: boolean;
}

/** The machines kept ready-made between exercises. */
export type SavedMachines = 'ready' | 'missing' | 'stale' | 'partial' | 'not_required';

export interface InstallableScenario {
  name: string;
  title: string;
  version: number | null;
  installed: boolean;
  db_version: number | null;
  templates: ScenarioTemplateState;
  baselines: { state: SavedMachines; detail?: string };
  status: ScenarioInstallStatus;
  vm_count: number;
  /** Live or scheduled exercises that need it. */
  exercises: { id: number; title: string; status: string }[];
}

export interface InstallableScenarioList {
  scenarios: InstallableScenario[];
  templates_error?: string | null;
  errors?: string[];
}

export interface ScenarioJob {
  job_id: string;
  scenario: string;
  title?: string;
  action?: 'install' | 'uninstall';
  status: 'pending' | 'running' | 'done' | 'error';
  message?: string;
  warnings?: string[];
}

export const isRunning = (job: Pick<ScenarioJob, 'status'> | null | undefined): boolean => job?.status === 'pending' || job?.status === 'running';

const base = '/api/v1/admin';
export const scenarioInstallApi = {
  list: () => http.get<InstallableScenarioList>(`${base}/scenarios/installable`),
  start: (name: string, action: 'install' | 'uninstall') => http.post<ScenarioJob>(`${base}/scenarios/${encodeURIComponent(name)}/${action}`, {}),
  /** Every job of the last hour, so a reloaded page finds the one still running. */
  jobs: async () => (await http.get<{ items: (ScenarioJob & { _kind: string })[] }>(`${base}/progress`)).items.filter((j) => j._kind === 'scenario'),
};

/** One chip for "can I play this?". */
export function readinessChip(status: string): { label: string; tone: Tone } {
  switch (status) {
    case 'ready':
      return { label: 'Ready', tone: 'success' };
    case 'needs_baselines':
      return { label: 'Ready, starts slowly', tone: 'info' };
    case 'update_available':
      return { label: 'Update available', tone: 'warning' };
    case 'needs_templates':
      return { label: 'Not ready', tone: 'warning' };
    case 'available':
      return { label: 'Not installed', tone: 'neutral' };
    default:
      return { label: 'Could not check', tone: 'neutral' };
  }
}

/** Why a scenario has that chip, for the organization's own page. */
export function readinessNote(status: string, detail: string | null | undefined): string | null {
  switch (status) {
    case 'needs_baselines':
      return 'Its machines are not saved yet, so preparing an exercise takes longer.';
    case 'update_available':
      return 'A newer version of this scenario can be installed.';
    case 'needs_templates':
      return `An exercise cannot be prepared yet. Machine templates missing in Proxmox: ${detail || 'unknown'}.`;
    case 'unknown':
      return detail ?? null;
    default:
      return null;
  }
}

export function savedMachinesText(scenario: Pick<InstallableScenario, 'baselines' | 'vm_count' | 'installed'>): string | null {
  if (!scenario.installed) return null;
  switch (scenario.baselines.state) {
    case 'ready':
      return `All ${scenario.vm_count} machines are saved, so exercises start quickly.`;
    case 'missing':
      return 'No machines are saved yet, so exercises start slowly.';
    case 'stale':
      return 'The saved machines are from an older version and are not used, so exercises start slowly.';
    case 'partial':
      return 'Only some machines are saved, so exercises start slowly.';
    case 'not_required':
      return null;
  }
}

export interface InstallAction {
  label: string;
  /** Asked before it starts, when it removes something. */
  confirm: string | null;
  /** Why it cannot start now. */
  blocked: string | null;
}

/** The one step that brings a scenario closer to ready; null when there is nothing to do. */
export function installAction(scenario: InstallableScenario): InstallAction | null {
  const { status, baselines, templates } = scenario;
  if (status === 'ready' || status === 'unknown') return null;
  const replaces = scenario.installed && (baselines.state === 'stale' || baselines.state === 'partial' || (status === 'update_available' && baselines.state === 'ready'));
  const label = status === 'available' ? 'Install' : status === 'update_available' ? 'Update' : status === 'needs_templates' ? 'Finish install' : baselines.state === 'missing' ? 'Save machines' : 'Rebuild machines';
  const live = scenario.exercises.find((e) => e.status !== 'scheduled');
  return {
    label,
    confirm: replaces ? 'Its saved machines are deleted from Proxmox and built again. Exercises with it cannot be prepared until that is done.' : null,
    blocked: live ? `“${live.title}” is using it. Stop it first.` : templates.manual.length ? `Make these machine templates in Proxmox first: ${templates.manual.join(', ')}.` : null,
  };
}
