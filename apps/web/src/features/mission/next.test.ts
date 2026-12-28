import { describe, expect, it } from 'vitest';
import type { Drill } from '@/api/types';
import { ROSTER_CHECK } from '../exercises/startChecks';
import { currentDrill, nextStep } from './next';

const drill = (id: number, status: string, env: Record<string, unknown> = {}, extra: Partial<Drill> = {}): Drill => ({
  id,
  title: `D${id}`,
  drill_type: 'individual',
  status,
  scenario_id: 1,
  created_at: `2026-11-0${id}T00:00:00`,
  environment_config: env,
  ...extra,
});
const check = (id: string, state = 'ready') => ({ id, label: id, state, required: true });
const ok = [check(ROSTER_CHECK), check('web')];
const noPlayers = [check(ROSTER_CHECK, 'needs_attention'), check('web')];
const built = { provision_status: 'started', provision_run_id: 1 };
const step = (d: Drill | undefined, checks: Parameters<typeof nextStep>[1] = ok, admin = true) => nextStep(d, checks, admin);

describe('currentDrill', () => {
  it('is the exercise that is ready, not a newer one that is not prepared', () => {
    expect(currentDrill([drill(9, 'scheduled'), drill(3, 'scheduled', built)])?.id).toBe(3);
  });
  it('is a finished exercise whose machines block the rest, unless one is live', () => {
    const stuck = drill(1, 'completed', { provision_run_id: 1, cleanup_status: 'failed' });
    expect(currentDrill([drill(2, 'scheduled'), stuck])?.id).toBe(1);
    expect(currentDrill([drill(2, 'paused'), stuck])?.id).toBe(2);
    expect(currentDrill([drill(1, 'completed', { provision_run_id: 1, cleanup_status: 'stopped' })])).toBeUndefined();
  });
});

describe('nextStep', () => {
  it('creates an exercise when there is none, which only admins can do', () => {
    expect(step(undefined)?.kind).toBe('create');
    expect(step(undefined, ok, false)?.kind).toBe('wait');
  });
  it.each(['active', 'paused'])('opens the live range of an %s exercise', (status) => {
    expect(step(drill(2, status))).toMatchObject({ kind: 'link', to: '/live/2' });
  });
  it('sends a failed cleanup to its exercise, and waits for one under way', () => {
    const env = { provision_run_id: 1, cleanup_error: 'storage is busy' };
    expect(step(drill(1, 'completed', { ...env, cleanup_status: 'failed' }))).toMatchObject({ kind: 'link', to: '/exercises?drill=1', detail: expect.stringContaining('storage is busy') });
    expect(step(drill(1, 'completed', { ...env, cleanup_status: 'stopping' }))?.kind).toBe('wait');
  });
  it('gives no advice until the checks are known', () => {
    expect(step(drill(2, 'scheduled', built), 'loading')).toBeNull();
    expect(step(drill(2, 'scheduled', built), 'failed')).toMatchObject({ kind: 'link', label: 'Open exercise' });
  });
  it('asks for players first', () => {
    for (const env of [{}, { provision_status: 'starting' }, built]) expect(step(drill(2, 'scheduled', env), noPlayers)).toMatchObject({ label: 'Add players', to: '/players?drill=2' });
  });
  it('prepares, waits for the build, then starts', () => {
    expect(step(drill(2, 'scheduled'))?.kind).toBe('prepare');
    expect(step(drill(2, 'scheduled', { provision_status: 'validating' }))?.label).toBe('See the build');
    expect(step(drill(2, 'scheduled', built))?.kind).toBe('start');
  });
  it('starts only when every required check passed', () => {
    const d = drill(2, 'scheduled', { ...built, provision_status: 'validation_failed' });
    expect(step(d, [...ok, check('dns', 'needs_attention')])).toMatchObject({ kind: 'link', detail: expect.stringContaining('1 range check has') });
    expect(step(d, [])?.kind).toBe('link');
    expect(step(d)?.kind).toBe('start');
  });
  it('retries a failed build and says why it failed', () => {
    expect(step(drill(2, 'scheduled', { provision_status: 'failed', provision_error: 'Not enough RAM' }), 'loading')).toMatchObject({ kind: 'prepare', label: 'Retry preparation', detail: 'Not enough RAM' });
  });
  it('never offers to prepare an exercise without a scenario', () => {
    expect(step(drill(2, 'scheduled', {}, { scenario_id: null }))?.kind).toBe('link');
  });
});
