import { Snowflake } from 'lucide-react';
import type { ReactNode } from 'react';
import { RankBadge, ScoreBar } from '@/components/RankBadge';
import { cn } from '@/lib/utils';
import { type Scoreboard, players } from './api';

/** A place says nothing about a team that has no points yet. */
export const hasScored = (t: Scoreboard['teams'][number]) => t.total !== 0 || Boolean(t.last_scored_at);

export const NoRank = () => (
  <span className="inline-flex h-8 w-8 items-center justify-center text-muted-foreground" title="No points yet">
    –
  </span>
);

interface Props {
  board: Scoreboard;
  highlightTeamId?: number | null;
  /** Beside the note that the board is frozen. */
  frozenAction?: ReactNode;
  /** Show the top players without a click. */
  openPlayers?: boolean;
}

/** Team standings with points per round. Shared by referees and players. */
export function ScoreboardView({ board, highlightTeamId, frozenAction, openPlayers }: Props) {
  const top = Math.max(0, ...board.teams.map((t) => t.total));
  const rounds = board.rounds as { id: number; number: number; name: string; status: string }[];
  // Points a referee gave while no round was running: in the total, so they need a column too.
  const outside = board.teams.some((t) => t.by_round?.none);
  const columns = [...rounds.map((r) => ({ key: String(r.id), label: `R${r.number}`, title: r.name })), ...(outside ? [{ key: 'none', label: 'Other', title: 'Points given while no round was running' }] : [])];
  const teams = new Map(board.teams.map((t) => [t.team_id, t]));
  return (
    <div className="space-y-3">
      {board.frozen && (
        <div role="status" className="flex flex-wrap items-center gap-2 rounded-2xl border border-info/40 bg-info/10 px-3 py-2">
          <Snowflake className="h-4 w-4 shrink-0 text-info" />
          <span className="min-w-0 flex-1 basis-56">The scoreboard is frozen. Final points are revealed when the round ends.</span>
          {frozenAction}
        </div>
      )}
      <div className="panel overflow-x-auto rounded-lg">
        <table className="w-full text-left">
          <thead className="border-b border-border text-xs font-semibold text-muted-foreground">
            <tr>
              <th className="w-20 px-4 py-3">Rank</th>
              <th>Team</th>
              {columns.map((c) => (
                <th key={c.key} title={c.title} className="hidden w-24 text-right sm:table-cell">
                  {c.label}
                </th>
              ))}
              <th className="w-28 px-4 text-right">Total</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {board.teams.map((t) => (
              <tr key={t.team_id} className={cn(highlightTeamId === t.team_id && 'bg-muted')}>
                <td className="px-4 py-3">{hasScored(t) ? <RankBadge rank={t.rank} /> : <NoRank />}</td>
                <td className="py-2">
                  <Dot color={t.color} />
                  <span className="font-medium">{t.name}</span>
                  <span className="ml-2 text-xs text-muted-foreground">{players(t.members ?? 0)}</span>
                  <ScoreBar value={t.total} max={top} color={t.color} />
                  {/* A phone has no room for a column per round. */}
                  {columns.length > 0 && <span className="mt-1 block text-xs tabular-nums text-muted-foreground sm:hidden">{columns.map((c) => `${c.label} ${t.by_round?.[c.key] ?? 0}`).join(' · ')}</span>}
                </td>
                {columns.map((c) => (
                  <td key={c.key} className="hidden text-right tabular-nums text-muted-foreground sm:table-cell">
                    {t.by_round?.[c.key] ?? 0}
                  </td>
                ))}
                <td className="px-4 text-right text-xl font-extrabold tabular-nums">{t.total}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {board.players.length > 0 && (
        <details open={openPlayers}>
          <summary className="cursor-pointer text-muted-foreground">Top players</summary>
          <ol className="mt-2 divide-y divide-border rounded-lg border border-border bg-card">
            {board.players.slice(0, 10).map((p, i) => {
              const team = teams.get(p.team_id ?? 0);
              return (
                <li key={p.user_id} className="flex items-center justify-between gap-3 px-4 py-2">
                  <span className="min-w-0 break-words">
                    {i + 1}. {p.name ?? `User ${p.user_id}`}
                    {team && (
                      <span className="ml-2 whitespace-nowrap text-xs text-muted-foreground">
                        <Dot color={team.color} />
                        {team.name}
                      </span>
                    )}
                  </span>
                  <span className="tabular-nums">{p.total}</span>
                </li>
              );
            })}
          </ol>
        </details>
      )}
    </div>
  );
}

const Dot = ({ color }: { color: string | null | undefined }) => <span className="mr-2 inline-block h-2.5 w-2.5 rounded-full align-middle" style={{ background: color ?? 'currentColor' }} aria-hidden />;
