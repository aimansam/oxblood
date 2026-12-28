import type { Drill } from '@/api/types';
import { viewOf } from '../exercises/filter';
import { hasMachines } from '../exercises/state';

/** Over, but its machines are still there, so nothing else can use the range. */
export const blocksRange = (drill: Drill): boolean => viewOf(drill) === 'archive' && hasMachines(drill);

const isLive = (drill: Drill) => drill.status === 'active' || drill.status === 'paused';

const rank = (drill: Drill) => (isLive(drill) ? 0 : blocksRange(drill) ? 1 : 2);

/** When something last happened to it: it ended, else started, else was created. */
const lastChange = (drill: Drill) => drill.actual_end_at ?? drill.actual_start_at ?? drill.created_at ?? '';

/** What needs attention first, however old; then the latest to change. */
export function recentDrills(drills: Drill[], limit: number): Drill[] {
  return [...drills].sort((a, b) => rank(a) - rank(b) || lastChange(b).localeCompare(lastChange(a))).slice(0, limit);
}

export interface Counts {
  /** Paused ones too: their machines are running. */
  live: number;
  paused: number;
  scheduled: number;
  completed: number;
}

export function countDrills(drills: Drill[]): Counts {
  const of = (status: string) => drills.filter((d) => d.status === status).length;
  return { live: of('active') + of('paused'), paused: of('paused'), scheduled: of('scheduled'), completed: of('completed') };
}

/** The title over the exercise that matters now. */
export function headline(drill: Drill | undefined): string {
  if (drill?.environment_config?.cleanup_status === 'stopping') return 'Cleaning up';
  if (drill && blocksRange(drill)) return 'Needs cleanup';
  if (drill?.status === 'active') return 'Live exercise';
  return drill?.status === 'paused' ? 'Paused exercise' : 'Next exercise';
}
