import { api, unwrap } from '@/api/client';
import type { components } from '@/api/schema';

export type Player = components['schemas']['PlayerOut'];
/** Every Red and Blue account. Shared by the full list and the check for people who already have one. */
export const playersQuery = {
  queryKey: ['players'],
  queryFn: async () => (await api.GET('/api/v2/players').then(unwrap)).players,
};

export type SideFilter = 'all' | 'red' | 'blue';

const CURRENT = ['active', 'paused', 'scheduled'];

/** The exercises a player still has to play or is playing, and the ones that are over. */
export function splitExercises(player: Player) {
  const current = player.exercises.filter((e) => CURRENT.includes(e.status));
  return { current, past: player.exercises.filter((e) => !CURRENT.includes(e.status)) };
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
