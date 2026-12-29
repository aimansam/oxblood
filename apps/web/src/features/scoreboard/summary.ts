import type { Drill } from '@/api/types';
import type { Round, Scoreboard } from '../competition/api';
import { nextDrill } from '../exercises/filter';
import type { PlayerRow } from './api';

/** The exercise whose points people want to see: the one that runs, then the last result, then the next one. */
export function boardDrill(list: Drill[]): Drill | undefined {
  const running = list.find((d) => d.status === 'active') ?? list.find((d) => d.status === 'paused');
  const finished = list.filter((d) => d.status === 'completed').sort((a, b) => (b.actual_end_at ?? '').localeCompare(a.actual_end_at ?? ''));
  return running ?? finished[0] ?? nextDrill(list) ?? list[0];
}

/** Where an exercise stands, in a few words. */
export function progress(status: string, rounds: Pick<Round, 'name' | 'status'>[]): string {
  if (status === 'scheduled') return 'Not started yet';
  if (status === 'completed') return 'Final result';
  if (status === 'cancelled') return 'Cancelled, so there is no final result';
  if (rounds.length === 0) return '';
  const current = rounds.find((r) => r.status === 'active');
  if (current) return `${current.name} of ${rounds.length}`;
  const next = rounds.find((r) => r.status === 'pending');
  if (!next) return 'All rounds are played';
  return next === rounds[0] ? `${next.name} has not started` : `${next.name} of ${rounds.length} is next`;
}

/** Points and players per side in plain Red against Blue. */
export function sideTotals(rows: Pick<PlayerRow, 'side' | 'total_points'>[]) {
  return (['red', 'blue'] as const).map((side) => {
    const own = rows.filter((r) => r.side === side);
    return { side, players: own.length, points: own.reduce((sum, r) => sum + r.total_points, 0) };
  });
}

/** Identifies one freeze, so that live points shown during it are hidden again at the next. */
export function freezeOf(board: Scoreboard | undefined): { key: string; at: string } | null {
  if (!board?.frozen) return null;
  const round = (board.rounds as { id: number; status: string; freeze_at?: string | null }[]).find((r) => r.status === 'active' && r.freeze_at);
  return round?.freeze_at ? { key: `${round.id} ${round.freeze_at}`, at: round.freeze_at } : null;
}
