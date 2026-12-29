import { useQuery } from '@tanstack/react-query';
import type { components } from '@/api/schema';
import { api, unwrap } from '@/api/client';
import { useScoreboard } from '../competition/api';

export type Entry = components['schemas']['LeaderboardEntryOut'];
export type PlayerRow = ReturnType<typeof rankEntries>[number];

/** Every player of an exercise by points, also the ones without any. */
export const useLeaderboard = (drillId: number | null, enabled = true) =>
  useQuery({
    queryKey: ['leaderboard', drillId],
    enabled: drillId !== null && enabled,
    refetchInterval: 10_000,
    queryFn: async () => rankEntries((await api.GET('/api/v2/leaderboard/drill/{drill_id}', { params: { path: { drill_id: drillId as number }, query: { limit: 500 } } }).then(unwrap)).leaderboard),
  });

export function rankEntries(entries: Entry[]) {
  return entries.map((e, i) => ({ ...e, rank: Number(e.rank || i + 1), name: e.username || `User ${e.user_id}` }));
}

/** A place says nothing about a player without points or flags. */
export const hasResult = (row: Pick<Entry, 'total_points' | 'flags_captured'>) => row.total_points !== 0 || row.flags_captured > 0;

/** The standings as the players see them: per team in a competition, else per player. */
export function useStandings(drillId: number) {
  const board = useScoreboard(drillId, { asPlayer: true });
  const free = board.data?.teams.length === 0;
  const players = useLeaderboard(drillId, free);
  const failed = board.isError ? board : free && players.isError ? players : null;
  return {
    board: board.data,
    players: free ? players.data : undefined,
    ready: Boolean(board.data && (!free || players.data)),
    /** When the clock in `board` was read. */
    readAt: board.dataUpdatedAt,
    updatedAt: free ? Math.min(board.dataUpdatedAt, players.dataUpdatedAt) : board.dataUpdatedAt,
    error: failed?.error ?? null,
    retry: () => {
      void board.refetch();
      if (free) void players.refetch();
    },
  };
}
