import { http } from '@/api/http';

export type ScenarioInstallStatus =
  | 'ready'
  | 'available'
  | 'update_available'
  | 'needs_templates'
  | 'needs_baselines';

export interface ScenarioTemplateState {
  required: string[];
  missing: string[];
  bakeable: string[];
  manual: string[];
  ready: boolean;
  error?: string | null;
}

export interface ScenarioBaselineState {
  state: 'ready' | 'missing' | 'stale' | 'partial' | 'not_required';
  detail?: string;
}

export interface InstallableScenario {
  name: string;
  title: string;
  version: number | null;
  duration_min: number | null;
  source_path: string;
  installed: boolean;
  db_version: number | null;
  update_available: boolean;
  auto_baseline: boolean;
  templates: ScenarioTemplateState;
  baselines: ScenarioBaselineState;
  ready: boolean;
  status: ScenarioInstallStatus;
  vm_count: number;
  storage_estimate_gb: number;
}

export interface InstallableScenarioList {
  scenarios: InstallableScenario[];
  templates_error?: string | null;
  errors?: string[];
}

export interface ScenarioBaselineRemoved {
  scenario?: string;
  role: string;
  vmid: number;
  instance?: number;
  scenario_version?: number;
  vm_state?: string;
}

export interface ScenarioTemplateRemoved {
  name: string;
  vmid: number;
  state?: string;
}

export interface ScenarioInstallJob {
  job_id: string;
  scenario: string;
  action?: 'install' | 'uninstall';
  status: 'pending' | 'running' | 'done' | 'error';
  step?: string;
  message?: string;
  result?: {
    name: string;
    title?: string;
    version?: number | null;
    db_version?: number | null;
    installed?: boolean;
    archived?: boolean;
    templates_baked?: { name: string; status?: string; vmid?: number | null }[];
    baselines?: { state: string; built?: boolean; detail?: string | null };
    baselines_removed?: ScenarioBaselineRemoved[];
    templates_removed?: ScenarioTemplateRemoved[];
    warnings?: string[];
  };
  warnings?: string[];
  error?: string;
}

export const scenarioInstallApi = {
  list: () => http.get<InstallableScenarioList>('/api/v1/admin/scenarios/installable'),
  install: (name: string) =>
    http.post<{ job_id: string; scenario: string; status: string }>(
      `/api/v1/admin/scenarios/${encodeURIComponent(name)}/install`,
      {},
    ),
  uninstall: (name: string, input: { remove_templates?: boolean; instance?: number } = {}) =>
    http.post<{ job_id: string; scenario: string; status: string }>(
      `/api/v1/admin/scenarios/${encodeURIComponent(name)}/uninstall`,
      input,
    ),
  progress: (jobId: string) =>
    http.get<ScenarioInstallJob>(`/api/v1/admin/progress/scenario/${encodeURIComponent(jobId)}`),
};

export function installStatusLabel(scenario: Pick<InstallableScenario, 'status'>): string {
  switch (scenario.status) {
    case 'ready':
      return 'Ready';
    case 'available':
      return 'Not installed';
    case 'update_available':
      return 'Update available';
    case 'needs_templates':
      return 'Templates missing';
    case 'needs_baselines':
      return 'Baselines missing';
  }
}

export function installStatusTone(scenario: Pick<InstallableScenario, 'status'>): string {
  switch (scenario.status) {
    case 'ready':
      return 'text-success';
    case 'available':
      return 'text-muted-foreground';
    case 'update_available':
    case 'needs_templates':
    case 'needs_baselines':
      return 'text-warning';
  }
}
