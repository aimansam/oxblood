/** Pure helpers for the Reports pages: what a finished exercise left behind, in words and in a CSV file. */
import { csvText } from '@/lib/csv';
import { formatWhen } from '@/lib/utils';
import { STATES } from '../skills/words';
import type { Report, ReportRow, Result } from './api';

/** "1 h 05 min", "42 min", "—" for a duration in seconds. */
export function durationText(seconds: number | null | undefined): string {
  if (seconds == null || !Number.isFinite(seconds) || seconds < 0) return '—';
  if (seconds > 0 && seconds < 30) return 'under 1 min';
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min`;
  return `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, '0')} min`;
}

const sameDay = (a: string | null | undefined, b: string | null | undefined) => formatWhen(a, { dateStyle: 'short' }) === formatWhen(b, { dateStyle: 'short' });

/** "Dec 29, 2026, 9:05 PM to 10:35 PM" */
export const period = (start: string | null | undefined, end: string | null | undefined) => `${formatWhen(start)} to ${sameDay(start, end) ? formatWhen(end, { timeStyle: 'short' }) : formatWhen(end)}`;

/** The clock is enough for what happened on the day of the exercise. */
export const momentTime = (at: string | null | undefined, day: string | null | undefined) => (sameDay(at, day) ? formatWhen(at, { timeStyle: 'short' }) : formatWhen(at));

export const count = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

export const format = (type: string) => (type === 'team' ? 'Team competition' : 'Free play');

/** A side is stored as "red"; teams and players have their own names. */
export const contender = (result: Result, name: string) => (result.kind === 'side' ? name[0].toUpperCase() + name.slice(1) : name);

/** The result in one sentence. */
export function headline(result: Result | null | undefined): string {
  if (!result) return 'Nobody scored.';
  const points = count(result.points, 'point');
  const second = result.second && contender(result, result.second);
  if (!result.winner) return `It ended level at ${points}.`;
  const won = `${contender(result, result.winner)} won with ${points}`;
  if (!second || result.second_points == null) return `${won}.`;
  const lead = result.points - result.second_points;
  return lead > 0 ? `${won}, ${lead} ahead of ${second}.` : `${won}. ${second} has as many, but got there later.`;
}

/** For the list: who won, and the points of the first two. */
export function shortResult(result: Result | null | undefined): { who: string; points: string } {
  if (!result) return { who: 'Nobody scored', points: '' };
  const points = result.second_points == null ? count(result.points, 'point') : `${result.points} to ${result.second_points} points`;
  return { who: result.winner ? `${contender(result, result.winner)} won` : 'Ended level', points };
}

export function searchReports(rows: ReportRow[], query: string): ReportRow[] {
  const q = query.trim().toLowerCase();
  if (!q) return rows;
  return rows.filter((r) => String(r.id) === q || [r.title, r.organization, r.result?.winner].some((text) => text?.toLowerCase().includes(q)));
}

export const percent = (share: number | null | undefined) => (share == null ? '—' : `${Math.round(share * 100)}%`);

/** One row per player, for a spreadsheet. */
export function resultsCsv({ players, board }: Report): string {
  const teams = new Map((board?.teams ?? []).map((t) => [t.name, t]));
  return csvText(
    ['place', 'player', 'side', 'team', 'team place', 'team points', 'points', 'flags', 'first captures', 'wrong guesses', 'accuracy %'],
    players.map((p) => {
      const team = teams.get(p.team ?? '');
      return [p.rank, p.user, p.side, p.team, team?.rank, team?.total, p.points, p.flags, p.first_bloods, p.wrong_attempts, p.accuracy == null ? null : Math.round(p.accuracy * 100)];
    }),
  );
}

/** One row per player with every skill and task of the exercise, for a spreadsheet. */
export function skillsCsv({ trained, players }: NonNullable<Report['skills']>): string {
  const next = (p: (typeof players)[number], side: string) => p.next.find((n) => n.side === side)?.position;
  return csvText(
    ['player', 'team', 'positions', ...trained.map((t) => `${t.label} (${t.code})`), 'next red position', 'next blue position'],
    players.map((p) => [p.user, p.team, p.positions.join('; '), ...trained.map(({ code }) => (p.skills[code] ? STATES[p.skills[code]].theirs.toLowerCase() : 'did not play that side')), next(p, 'red'), next(p, 'blue')]),
  );
}
