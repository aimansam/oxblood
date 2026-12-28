import type { components } from '@/api/schema';

export type Drill = components['schemas']['DrillOut'];
export type View = 'operations' | 'archive';

const OPERATIONS = new Set(['active', 'scheduled', 'paused']);

/** The tab an exercise is listed under. */
export const viewOf = (drill: Drill): View => (OPERATIONS.has(drill.status) ? 'operations' : 'archive');

/** Live first, then paused, then everything else. */
const rank = (drill: Drill) => (drill.status === 'active' ? 0 : drill.status === 'paused' ? 1 : 2);

/** Operations = anything still in play; Archive = finished. Matches the classic portal tabs. */
export function inView(drill: Drill, view: View): boolean {
  return viewOf(drill) === view;
}

export function filterDrills(drills: Drill[], view: View, query: string): Drill[] {
  const q = query.trim().toLowerCase();
  return drills
    .filter((d) => inView(d, view))
    .filter((d) => !q || d.title.toLowerCase().includes(q) || String(d.id) === q)
    .sort((a, b) => rank(a) - rank(b) || (b.created_at ?? '').localeCompare(a.created_at ?? ''));
}

const BUILD_ORDER = ['started', 'validation_failed', 'validating', 'starting', 'waiting', 'failed'];

/** How far along an exercise is, 0 being furthest: live, paused, built, building, failed to build, only planned. */
function stage(drill: Drill): number {
  if (drill.status !== 'scheduled') return rank(drill);
  const at = BUILD_ORDER.indexOf(String(drill.environment_config?.provision_status ?? ''));
  return 2 + (at < 0 ? BUILD_ORDER.length : at);
}

/** The exercise that matters now: the one furthest along, and among those only planned the soonest. */
export function nextDrill(drills: Drill[]): Drill | undefined {
  return drills
    .filter((d) => viewOf(d) === 'operations')
    .sort((a, b) => stage(a) - stage(b) || (a.scheduled_start_at ?? a.created_at ?? '').localeCompare(b.scheduled_start_at ?? b.created_at ?? ''))[0];
}
