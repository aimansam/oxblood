import type { components } from '@/api/schema';

export type Player = components['schemas']['PlayerOut'];
export type SideFilter = 'all' | 'red' | 'blue';

const CURRENT = ['active', 'paused', 'scheduled'];

/** The exercises a player still has to play or is playing, and how many are over. */
export function splitExercises(player: Player) {
  const current = player.exercises.filter((e) => CURRENT.includes(e.status));
  return { current, past: player.exercises.length - current.length };
}

/** Search looks at the username, the team and the exercise title. */
export function filterPlayers(players: Player[], query: string, side: SideFilter): Player[] {
  const q = query.trim().toLowerCase();
  return players.filter(
    (p) =>
      (side === 'all' || p.role === side) &&
      (!q || [p.sub, ...p.exercises.flatMap((e) => [e.title, e.team ?? ''])].some((text) => text.toLowerCase().includes(q))),
  );
}
