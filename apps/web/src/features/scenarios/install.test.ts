import { describe, expect, it } from 'vitest';
import { installAction, isRunning, readinessChip, readinessNote, savedMachinesText, type InstallableScenario } from './install';

const base: InstallableScenario = {
  name: 'bank',
  title: 'Bank',
  version: 3,
  installed: true,
  db_version: 3,
  templates: { required: [], missing: [], bakeable: [], manual: [], ready: true },
  baselines: { state: 'ready' },
  status: 'ready',
  vm_count: 7,
  exercises: [],
};

describe('readiness', () => {
  it('tells "could not check" from "not ready"', () => {
    expect(readinessChip('unknown').label).toBe('Could not check');
    expect(readinessChip('needs_templates').label).toBe('Not ready');
    expect(readinessNote('unknown', 'Proxmox did not answer.')).toBe('Proxmox did not answer.');
    expect(readinessNote('needs_templates', 'tpl-opnsense')).toContain('tpl-opnsense');
    expect(readinessNote('ready', null)).toBeNull();
  });

  it('says what the saved machines mean for an exercise', () => {
    expect(savedMachinesText(base)).toBe('All 7 machines are saved, so exercises start quickly.');
    expect(savedMachinesText({ ...base, baselines: { state: 'stale' } })).toContain('older version');
    expect(savedMachinesText({ ...base, installed: false })).toBeNull();
  });
});

describe('installAction', () => {
  it('offers nothing when there is nothing to do or nothing is known', () => {
    expect(installAction(base)).toBeNull();
    expect(installAction({ ...base, status: 'unknown' })).toBeNull();
  });

  it('asks first only when saved machines are deleted', () => {
    const outdated: InstallableScenario = { ...base, status: 'update_available', baselines: { state: 'stale' } };
    expect(installAction(outdated)).toMatchObject({ label: 'Update', blocked: null });
    expect(installAction(outdated)?.confirm).toContain('deleted');
    expect(installAction({ ...base, status: 'needs_baselines', baselines: { state: 'stale' } })?.label).toBe('Rebuild machines');
    expect(installAction({ ...base, status: 'needs_baselines', baselines: { state: 'missing' } })).toEqual({ label: 'Save machines', confirm: null, blocked: null });
    expect(installAction({ ...base, installed: false, status: 'available', baselines: { state: 'missing' } })).toEqual({ label: 'Install', confirm: null, blocked: null });
  });

  it('says why it cannot start', () => {
    const manual: InstallableScenario = { ...base, installed: false, status: 'available', templates: { ...base.templates, manual: ['tpl-opnsense'] } };
    expect(installAction(manual)?.blocked).toContain('tpl-opnsense');
    const live: InstallableScenario = { ...base, status: 'needs_baselines', exercises: [{ id: 1, title: 'Friday', status: 'active' }] };
    expect(installAction(live)?.blocked).toBe('“Friday” is using it. Stop it first.');
    expect(installAction({ ...live, exercises: [{ id: 1, title: 'Friday', status: 'scheduled' }] })?.blocked).toBeNull();
  });
});

it('knows a job that is still going', () => {
  expect([null, { status: 'pending' as const }, { status: 'running' as const }, { status: 'done' as const }].map(isRunning)).toEqual([false, true, true, false]);
});
