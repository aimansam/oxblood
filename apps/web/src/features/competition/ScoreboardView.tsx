import { Snowflake } from 'lucide-react';
import { RankBadge, ScoreBar } from '@/components/RankBadge';
import { cn } from '@/lib/utils';
import { type Scoreboard, players } from './api';

/** A place says nothing about a team that has no points yet. */
export const hasScored = (t: Scoreboard['teams'][number]) => t.total !== 0 || Boolean(t.last_scored_at);

/** Team standings with points per round. Shared by referees, players and the projector view. */
export function ScoreboardView({ board, highlightTeamId }: { board: Scoreboard; highlightTeamId?: number | null }) {
  const top = Math.max(0, ...board.teams.map((t) => t.total));
  const rounds = board.rounds as { id: number; number: number; name: string; status: string }[];
  // Points a referee gave while no round was running: in the total, so they need a column too.
  const outside = board.teams.some((t) => t.by_round?.none);
  return (
    <div className="space-y-3">
      {board.frozen && (
        <p role="status" className="flex items-center gap-2 rounded-2xl border border-info/40 bg-info/10 px-3 py-2">
          <Snowflake className="h-4 w-4 shrink-0 text-info" /> The scoreboard is frozen. Final points are revealed when the round ends.
        </p>
      )}
      <div className="panel overflow-x-auto rounded-lg">
        <table className="w-full text-left">
          <thead className="border-b border-border text-xs font-semibold text-muted-foreground">
            <tr>
              <th className="px-4 py-3">Rank</th>
              <th>Team</th>
              {rounds.map((r) => (
                <th key={r.id} className="text-right">
                  R{r.number}
                </th>
              ))}
              {outside && (
                <th className="text-right" title="Points given while no round was running">
                  Other
                </th>
              )}
              <th className="px-4 text-right">Total</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {board.teams.map((t) => (
              <tr key={t.team_id} className={cn(highlightTeamId === t.team_id && 'bg-muted')}>
                <td className="px-4 py-3">{hasScored(t) ? <RankBadge rank={t.rank} /> : <span className="inline-flex h-8 w-8 items-center justify-center text-muted-foreground" title="No points yet">–</span>}</td>
                <td>
                  <span className="mr-2 inline-block h-2.5 w-2.5 rounded-full align-middle" style={{ background: t.color ?? 'currentColor' }} aria-hidden />
                  <span className="font-medium">{t.name}</span>
                  <span className="ml-2 text-xs text-muted-foreground">{players(t.members ?? 0)}</span>
                  <ScoreBar value={t.total} max={top} color={t.color} />
                </td>
                {rounds.map((r) => (
                  <td key={r.id} className="text-right tabular-nums text-muted-foreground">
                    {t.by_round?.[String(r.id)] ?? 0}
                  </td>
                ))}
                {outside && <td className="text-right tabular-nums text-muted-foreground">{t.by_round?.none ?? 0}</td>}
                <td className="px-4 text-right text-xl font-extrabold tabular-nums">{t.total}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {board.players.length > 0 && (
        <details>
          <summary className="cursor-pointer text-muted-foreground">Top players</summary>
          <ol className="mt-2 divide-y divide-border rounded-lg border border-border">
            {board.players.slice(0, 10).map((p, i) => (
              <li key={p.user_id} className="flex justify-between px-4 py-2">
                <span>
                  {i + 1}. {p.name ?? `User ${p.user_id}`}
                </span>
                <span className="tabular-nums">{p.total}</span>
              </li>
            ))}
          </ol>
        </details>
      )}
    </div>
  );
}
