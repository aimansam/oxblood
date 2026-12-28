import type { DrillStatus } from '@/api/types';

const HOUR = 60 * 60 * 1000;

export interface ProvisionPhase {
  status: string;
  ready: boolean;
  /** The build did not finish: the server said so, refused to start it, or it ran for over an hour. */
  failed: boolean;
  validationFailed: boolean;
  /** The exercise itself was stopped, so there is nothing left to build or retry. */
  stopped: boolean;
  terminal: boolean;
  running: number;
  total: number;
  title: string;
  /** What the server says it is doing, or what went wrong. */
  detail: string | null;
}

const count = (running: number, total: number) => `${running} of ${total} machine${total === 1 ? '' : 's'} running`;

/**
 * What the Provision step shows, from the server's status. Windows OOBE and AD promotion are slow, so
 * a build is only called timed out after an hour. `refused` is the reason the server gave for not
 * starting the build; it only counts while the server has no build of its own to report.
 */
export function provisionPhase(data: DrillStatus | undefined, startedAt: number | null = null, now: number = Date.now(), refused: string | null = null): ProvisionPhase {
  const env = (data?.environment_config ?? {}) as Record<string, unknown>;
  const phaseName = data?.lifecycle?.provision_phase;
  const known = String(env.provision_status || '').toLowerCase();
  const status = known || String(phaseName || (env.provision_run_id ? 'started' : 'starting')).toLowerCase();
  const note = typeof env.provision_error === 'string' && env.provision_error ? env.provision_error : null;
  const assets = data?.provision?.assets ?? [];
  const running = assets.filter((a) => a.status === 'running').length;
  const total = assets.length;
  const base = { status, running, total, ready: false, failed: false, validationFailed: false, stopped: false, terminal: false };

  if (data?.status === 'cancelled' || data?.status === 'completed') {
    return { ...base, stopped: true, terminal: true, title: 'This exercise was stopped', detail: 'Its range is not being built any more. Create a new exercise to try again.' };
  }
  if (status === 'started' || status === 'ready' || phaseName === 'ready') {
    return { ...base, ready: true, terminal: true, title: 'The range is ready', detail: null };
  }
  if (status === 'validation_failed') {
    return { ...base, validationFailed: true, terminal: true, title: 'The range is built, but some checks failed', detail: null };
  }
  const buildFailed = status.includes('fail');
  if (refused && (!known || buildFailed || status === 'cancelled')) {
    return { ...base, failed: true, terminal: true, title: 'The build could not start', detail: refused };
  }
  if (status === 'cancelled') {
    return { ...base, failed: true, terminal: true, title: 'The build was cancelled', detail: 'The range is not being built. Retry to build it again.' };
  }
  if (buildFailed) {
    return { ...base, failed: true, terminal: true, title: 'The build failed', detail: note };
  }
  if (startedAt !== null && now - startedAt >= HOUR) {
    return { ...base, failed: true, terminal: true, title: 'The build is taking too long', detail: 'It has run for over an hour without finishing. Check the machines on the Infrastructure page before you retry.' };
  }
  if (status === 'validating') {
    return { ...base, title: 'Checking that the range is ready', detail: note };
  }
  const allUp = total > 0 && running === total;
  // With one range per match the count is only the first range's, so once it is up the server's note says more.
  if (total === 0 || (allUp && note)) return { ...base, title: 'Building the range', detail: note };
  return { ...base, title: count(running, total), detail: note ?? (allUp ? 'Finishing the setup inside the machines.' : null) };
}

/** "Under 1 min", "4 min", "1 h 5 min". */
export function buildTime(ms: number): string {
  const minutes = Math.floor(Math.max(0, ms) / 60_000);
  if (minutes < 1) return 'under 1 min';
  return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

const ACRONYMS = /^(vpn|dmz|dc|ad|siem|soc|dns|db|ot|hmi|plc)(\d*)$/;
const WORDS: Record<string, string> = { fw: 'firewall' };

/** "normal_workstation_2" -> "Normal workstation 2", "dc01" -> "DC01". */
export function machineName(role: string | null | undefined): string {
  const words = String(role ?? '').split('_').filter(Boolean).map((w) => (ACRONYMS.test(w) ? w.toUpperCase() : (WORDS[w] ?? w)));
  const text = words.join(' ');
  return text ? text[0].toUpperCase() + text.slice(1) : 'Machine';
}

const STATES: Record<string, string> = { planned: 'Waiting', cloning: 'Copying', booting: 'Starting up', running: 'Running', stopping: 'Stopping', stopped: 'Stopped', failed: 'Failed', orphaned: 'Needs cleanup' };
export const machineState = (status: string | null | undefined): string => STATES[String(status)] ?? String(status ?? '');
