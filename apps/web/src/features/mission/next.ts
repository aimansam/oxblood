import type { Drill } from '@/api/types';
import { nextDrill, viewOf } from '../exercises/filter';
import { ROSTER_CHECK, type RangeCheck, startBlockers } from '../exercises/startChecks';
import { exerciseState, hasMachines } from '../exercises/state';

export type NextKind = 'link' | 'prepare' | 'start' | 'create' | 'wait';
export interface Next {
  kind: NextKind;
  /** The button. A `wait` has none. */
  label: string;
  detail: string;
  /** Where a `link` goes. */
  to?: string;
}

/** What the range checks say: not known yet, not readable, or the list. */
export type Checks = RangeCheck[] | 'loading' | 'failed';

/** The exercise Mission Control is about: the live one, else one whose machines block the rest, else the next. */
export function currentDrill(drills: Drill[]): Drill | undefined {
  const next = nextDrill(drills);
  if (next && next.status !== 'scheduled') return next;
  return drills.find((d) => viewOf(d) === 'archive' && hasMachines(d)) ?? next;
}

/** The range exists, so its checks mean something. */
export const isBuilt = (drill: Drill): boolean => viewOf(drill) === 'operations' && (drill.status !== 'scheduled' || ['started', 'validation_failed'].includes(String(drill.environment_config?.provision_status ?? '')));

/** The one thing to do next, or null while that cannot be known yet. */
export function nextStep(drill: Drill | undefined, checks: Checks, isAdmin: boolean): Next | null {
  if (!drill) {
    return isAdmin
      ? { kind: 'create', label: 'New exercise', detail: 'Nothing is planned. Pick an organization to begin.' }
      : { kind: 'wait', label: '', detail: 'Nothing is planned. An admin has to create an exercise first.' };
  }
  const page = `/exercises?drill=${drill.id}`;
  const env = drill.environment_config ?? {};
  const { problem } = exerciseState(drill);

  if (viewOf(drill) === 'archive' || env.cleanup_status === 'stopping') {
    return env.cleanup_status === 'stopping'
      ? { kind: 'wait', label: '', detail: 'Its machines are being removed. The next exercise can be prepared after that.' }
      : { kind: 'link', label: 'Go to cleanup', detail: problem ?? 'Its machines are still there, so no other exercise can use the range.', to: page };
  }
  if (drill.status === 'active') return { kind: 'link', label: 'Open live range', detail: 'The exercise is running.', to: `/live/${drill.id}` };
  if (drill.status === 'paused') return { kind: 'link', label: 'Open live range', detail: 'The exercise is paused. Resume it from the live range.', to: `/live/${drill.id}` };

  if (drill.scenario_id == null) return { kind: 'link', label: 'Open exercise', detail: 'It has no scenario, so there is no range to prepare.', to: page };
  const provision = String(env.provision_status ?? '');
  if (provision === 'failed') return { kind: 'prepare', label: 'Retry preparation', detail: problem ?? 'The range could not be built.' };

  if (checks === 'loading') return null;
  if (checks === 'failed') return { kind: 'link', label: 'Open exercise', detail: 'Its players and range could not be checked.', to: page };
  const unmet = startBlockers(checks);
  const roster = unmet.find((c) => c.id === ROSTER_CHECK);
  if (roster) return { kind: 'link', label: 'Add players', detail: roster.detail || 'Both sides need at least one player.', to: `/players?drill=${drill.id}` };

  if (['waiting', 'starting', 'validating'].includes(provision)) return { kind: 'link', label: 'See the build', detail: 'The range is being built. You can start once it is ready.', to: page };
  if (!isBuilt(drill)) return { kind: 'prepare', label: 'Prepare range', detail: 'Players are in. Preparing builds the machines; the clock does not start yet.' };
  if (checks.length === 0 || unmet.length > 0) {
    const n = unmet.length;
    return { kind: 'link', label: 'Open exercise', detail: n ? `${n} range check${n === 1 ? ' has' : 's have'} to pass before it can start. They run again on their own.` : 'Waiting for the range checks.', to: page };
  }
  return { kind: 'start', label: 'Start exercise', detail: 'Players are in and every range check passed.' };
}
