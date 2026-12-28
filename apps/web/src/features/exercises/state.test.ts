import { describe, expect, it } from 'vitest';
import type { Drill } from '@/api/types';
import { exerciseState, exerciseWhen } from './state';

const drill = (status: string, env: Record<string, unknown> = {}, extra: Partial<Drill> = {}): Drill => ({
  id: 1,
  title: 't',
  drill_type: 'individual',
  status,
  scenario_id: 1,
  environment_config: env,
  created_at: '2026-11-01T08:00:00',
  ...extra,
});

describe('exerciseState', () => {
  it.each([
    [{}, 'Scheduled', 'Not built yet'],
    [{ provision_status: 'starting' }, 'Building', 'Being built'],
    [{ provision_status: 'validating' }, 'Checking', 'Built, being checked'],
    [{ provision_status: 'started', provision_run_id: 1 }, 'Ready', 'Ready'],
    [{ provision_status: 'validation_failed', provision_run_id: 1 }, 'Checks failed', 'Built, but some checks failed'],
    [{ provision_status: 'failed', cleanup_status: 'stopped' }, 'Build failed', 'Nothing was built'],
  ])('tells the scheduled states apart: %o', (env, label, range) => {
    expect(exerciseState(drill('scheduled', env))).toMatchObject({ label, range });
  });
  it('says why a build failed', () => {
    expect(exerciseState(drill('scheduled', { provision_status: 'failed', provision_error: 'Not enough RAM' })).problem).toBe('Not enough RAM');
  });
  it('a finished exercise no longer has a range, unless its cleanup failed', () => {
    const env = { provision_status: 'started', provision_run_id: 1 };
    expect(exerciseState(drill('completed', { ...env, cleanup_status: 'stopped' }))).toMatchObject({ label: 'Completed', range: 'Removed', problem: null });
    expect(exerciseState(drill('completed', { ...env, cleanup_status: 'stopping' })).range).toBe('Removing the machines');
    const stuck = exerciseState(drill('completed', { ...env, cleanup_status: 'failed', cleanup_error: 'storage is busy' }));
    expect(stuck).toMatchObject({ label: 'Cleanup failed', tone: 'danger' });
    expect(stuck.problem).toContain('storage is busy');
    expect(exerciseState(drill('cancelled')).range).toBe('Never built');
  });
});

describe('exerciseWhen', () => {
  it('never calls the creation date anything else', () => {
    expect(exerciseWhen(drill('scheduled'))).toMatch(/^Created /);
    expect(exerciseWhen(drill('scheduled', {}, { scheduled_start_at: '2026-12-01T08:00:00' }))).toMatch(/^Planned for /);
    expect(exerciseWhen(drill('active', {}, { actual_start_at: '2026-12-01T08:00:00' }))).toMatch(/^Started /);
    expect(exerciseWhen(drill('completed', {}, { actual_end_at: '2026-12-01T08:00:00' }))).toMatch(/^Ended /);
    expect(exerciseWhen(drill('cancelled'))).toMatch(/^Created /);
  });
});
