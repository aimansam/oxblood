import { describe, expect, it } from 'vitest';
import type { DrillStatus } from '@/api/types';
import { buildTime, machineName, machineState, provisionPhase } from './provision';

const withEnv = (env: Record<string, unknown>, states: string[] = [], status = 'scheduled'): DrillStatus =>
  ({ drill_id: 1, status, environment_config: env, provision: { run_id: 12, errors: [], assets: states.map((s, i) => ({ role: `m${i}`, status: s })) } }) as unknown as DrillStatus;

describe('provisionPhase', () => {
  it('is building, not finished, before the server has answered', () => {
    expect(provisionPhase(undefined)).toMatchObject({ terminal: false, ready: false, title: 'Building the range' });
  });
  it('counts the machines that are running', () => {
    const p = provisionPhase(withEnv({ provision_status: 'starting' }, ['running', 'running', 'booting', 'planned']));
    expect(p).toMatchObject({ terminal: false, running: 2, total: 4, title: '2 of 4 machines running' });
  });
  it('shows what the server says it is doing', () => {
    const note = 'Checking clean snapshots; building them on the first prepare.';
    expect(provisionPhase(withEnv({ provision_status: 'starting', provision_error: note }))).toMatchObject({ failed: false, title: 'Building the range', detail: note });
    // One range per match: the count is only the first range's, so it must not read as finished.
    const copies = provisionPhase(withEnv({ provision_status: 'starting', provision_error: 'Preparing the range for match 2 of 3.' }, ['running', 'running']));
    expect(copies).toMatchObject({ terminal: false, title: 'Building the range', detail: 'Preparing the range for match 2 of 3.' });
  });
  it('does not call the range ready while it is still being set up or checked', () => {
    expect(provisionPhase(withEnv({ provision_status: 'starting' }, ['running']))).toMatchObject({ ready: false, terminal: false });
    expect(provisionPhase(withEnv({ provision_status: 'validating' }, ['running']))).toMatchObject({ ready: false, terminal: false, title: 'Checking that the range is ready' });
  });
  it('is ready when provisioning started', () => {
    expect(provisionPhase(withEnv({ provision_status: 'started', provision_run_id: 12 }))).toMatchObject({ ready: true, terminal: true });
  });
  it('surfaces the provision error on failure', () => {
    const p = provisionPhase(withEnv({ provision_status: 'failed', provision_error: 'dc01 never got an IPv4 address' }));
    expect(p).toMatchObject({ failed: true, terminal: true, title: 'The build failed', detail: 'dc01 never got an IPv4 address' });
  });
  it('treats validation_failed as created-but-needs-attention, not as a failure', () => {
    expect(provisionPhase(withEnv({ provision_status: 'validation_failed' }))).toMatchObject({ validationFailed: true, failed: false, terminal: true });
  });
  it('says why a build was refused, unless one is running after all', () => {
    const why = 'Another exercise is using the range.';
    expect(provisionPhase(withEnv({}), 0, 0, why)).toMatchObject({ failed: true, title: 'The build could not start', detail: why });
    expect(provisionPhase(withEnv({ provision_status: 'failed', provision_error: 'old' }), 0, 0, why).detail).toBe(why);
    expect(provisionPhase(withEnv({ provision_status: 'starting' }), 0, 0, why)).toMatchObject({ failed: false, terminal: false });
  });
  it('ends when the build is cancelled or the exercise is stopped', () => {
    expect(provisionPhase(withEnv({ provision_status: 'cancelled' }))).toMatchObject({ failed: true, stopped: false, terminal: true });
    // Stopping mid-build leaves provision_status at "starting".
    expect(provisionPhase(withEnv({ provision_status: 'starting' }, [], 'cancelled'))).toMatchObject({ failed: false, stopped: true, terminal: true });
  });
  it('times out only after one hour', () => {
    const data = withEnv({ provision_status: 'waiting' });
    const start = 1_000_000;
    expect(provisionPhase(data, start, start + 59 * 60_000).failed).toBe(false);
    expect(provisionPhase(data, start, start + 61 * 60_000)).toMatchObject({ failed: true, terminal: true });
  });
});

describe('labels', () => {
  it('names machines the way people do', () => {
    expect(['normal_workstation_2', 'dc01', 'vpn_gateway', 'router_fw', ''].map(machineName)).toEqual(['Normal workstation 2', 'DC01', 'VPN gateway', 'Router firewall', 'Machine']);
    expect(machineState('planned')).toBe('Waiting');
    expect(machineState('something_new')).toBe('something_new');
  });
  it('gives the build time in minutes', () => {
    expect([30_000, 4 * 60_000 + 59_000, 65 * 60_000].map(buildTime)).toEqual(['under 1 min', '4 min', '1 h 5 min']);
  });
});
