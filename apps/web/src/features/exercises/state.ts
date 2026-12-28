import type { Drill } from '@/api/types';
import { type Tone, drillStatusTone } from '@/components/StatusChip';
import { formatWhen } from '@/lib/utils';

export interface ExerciseState {
  /** The one or two words on the chip. */
  label: string;
  tone: Tone;
  /** What is true of the range's machines right now. */
  range: string;
  /** What went wrong, when something did. */
  problem: string | null;
}

const text = (value: unknown): string | null => (typeof value === 'string' && value ? value : null);

/** The machines this exercise still has, or had: a run is recorded and its cleanup has not finished. */
export function hasMachines(drill: Drill): boolean {
  const env = drill.environment_config ?? {};
  return env.provision_run_id != null && env.provision_run_id !== '' && env.cleanup_status !== 'stopped';
}

/**
 * Where an exercise really is. Its status alone is not enough: everything from "not built" to "ready to
 * start" is `scheduled`, and a finished one may still have machines running.
 */
export function exerciseState(drill: Drill): ExerciseState {
  const env = drill.environment_config ?? {};
  const base = { ...drillStatusTone(drill.status), problem: null };

  if (env.cleanup_status === 'failed') {
    return { label: 'Cleanup failed', tone: 'danger', range: 'Machines left behind', problem: `Its machines could not be removed, so no other exercise can use the range. ${text(env.cleanup_error) ?? ''}`.trim() };
  }
  if (env.cleanup_status === 'stopping') return { ...base, range: 'Removing the machines' };

  if (drill.status === 'active' || drill.status === 'paused') return { ...base, range: drill.scenario_id == null ? 'No scenario' : 'Running' };

  if (drill.status === 'scheduled') {
    switch (env.provision_status) {
      case 'waiting':
      case 'starting':
        return { label: 'Building', tone: 'neutral', range: text(env.provision_error) ?? 'Being built', problem: null };
      case 'validating':
        return { label: 'Checking', tone: 'neutral', range: 'Built, being checked', problem: null };
      case 'started':
        return { label: 'Ready', tone: 'info', range: 'Ready', problem: null };
      case 'validation_failed':
        return { label: 'Checks failed', tone: 'danger', range: 'Built, but some checks failed', problem: 'Some range checks failed. They run again on their own, and Start works once they pass. To build the range again, duplicate this exercise and cancel it.' };
      case 'failed':
        return { label: 'Build failed', tone: 'danger', range: hasMachines(drill) ? 'Partly built' : 'Nothing was built', problem: text(env.provision_error) ?? 'The range could not be built.' };
      default:
        return { ...base, range: drill.scenario_id == null ? 'No scenario' : 'Not built yet' };
    }
  }

  if (hasMachines(drill)) return { ...base, range: 'Machines left behind', problem: 'Its machines were not removed, so no other exercise can use the range.' };
  return { ...base, range: env.provision_run_id ? 'Removed' : 'Never built' };
}

/** The date that matters most for an exercise, and what it is the date of. */
export function exerciseWhen(drill: Drill): string {
  if ((drill.status === 'active' || drill.status === 'paused') && drill.actual_start_at) return `Started ${formatWhen(drill.actual_start_at)}`;
  if (drill.status !== 'scheduled' && drill.actual_end_at) return `Ended ${formatWhen(drill.actual_end_at)}`;
  if (drill.status === 'scheduled' && drill.scheduled_start_at) return `Planned for ${formatWhen(drill.scheduled_start_at)}`;
  return `Created ${formatWhen(drill.created_at)}`;
}
