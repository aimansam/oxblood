import type { Drill } from '@/api/types';
import { hasMachines } from './state';

export interface Actions {
  prepare: boolean;
  prepareLabel: string;
  start: boolean;
  pause: boolean;
  resume: boolean;
  stop: boolean;
  /** Finished, but its machines are still there: the cleanup has to run again. */
  cleanup: boolean;
  edit: boolean;
  remove: boolean;
}

const PREPARING = new Set(['starting', 'waiting', 'validating']);

/** Which lifecycle actions make sense for a drill. Only what the server would accept is offered. */
export function availableActions(drill: Drill): Actions {
  const env = drill.environment_config ?? {};
  const provision = String(env.provision_status ?? '');
  const hasScenario = drill.scenario_id != null;
  const scheduled = drill.status === 'scheduled';
  const live = drill.status === 'active' || drill.status === 'paused';
  // With failed checks the range exists: it is started once they pass, not prepared a second time.
  const built = provision === 'started' || provision === 'validation_failed';
  const preparing = PREPARING.has(provision) && env.cleanup_status !== 'stopped';
  const failed = provision === 'failed';
  const cleaning = env.cleanup_status === 'stopping';

  return {
    prepare: scheduled && hasScenario && !built && !preparing && !cleaning,
    prepareLabel: failed ? 'Retry preparation' : 'Prepare range',
    start: scheduled && built,
    pause: drill.status === 'active',
    resume: drill.status === 'paused',
    stop: live || (scheduled && (built || preparing || failed)),
    cleanup: !scheduled && !live && !cleaning && hasMachines(drill),
    edit: scheduled,
    remove: !live && !preparing && !cleaning && !hasMachines(drill),
  };
}
