import { RankBadge, ScoreBar } from '@/components/RankBadge';
import { Chip } from '@/components/StatusChip';
import { players } from '../competition/api';
import { NoRank } from '../competition/ScoreboardView';
import { type PlayerRow, hasResult } from './api';
import { sideTotals } from './summary';

export const SIDES = { red: { label: 'Red', tone: 'danger', color: 'hsl(var(--danger))' }, blue: { label: 'Blue', tone: 'info', color: 'hsl(var(--info))' } } as const;
export const sideOf = (row: PlayerRow) => (row.side === 'red' || row.side === 'blue' ? SIDES[row.side] : null);

/** What each side scored together. */
export function SideCards({ sides }: { sides: ReturnType<typeof sideTotals> }) {
  return (
    <div className="grid grid-cols-2 gap-4">
      {sides.map((s) => (
        <div key={s.side} role="group" aria-label={`${SIDES[s.side].label} side`} className="panel rounded-lg px-4 py-3" style={{ borderTop: `4px solid ${SIDES[s.side].color}` }}>
          <div className="font-semibold">
            {SIDES[s.side].label} <span className="ml-1 text-xs font-normal text-muted-foreground">{players(s.players)}</span>
          </div>
          <div className="text-3xl font-extrabold tabular-nums">{s.points}</div>
        </div>
      ))}
    </div>
  );
}

/** Plain Red against Blue: the total of each side, and every player. */
export function PlayersBoard({ rows }: { rows: PlayerRow[] }) {
  const top = Math.max(0, ...rows.map((r) => r.total_points));
  return (
    <div className="space-y-4">
      <SideCards sides={sideTotals(rows)} />
      <div className="panel overflow-x-auto rounded-lg">
        <table className="w-full text-left">
          <thead className="border-b border-border text-xs font-semibold text-muted-foreground">
            <tr>
              <th className="w-20 px-4 py-3">Rank</th>
              <th>Player</th>
              <th className="w-20 text-right">Flags</th>
              <th className="w-28 px-4 text-right">Points</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {rows.map((r) => {
              const side = sideOf(r);
              return (
                <tr key={r.user_id}>
                  <td className="px-4 py-3">{hasResult(r) ? <RankBadge rank={r.rank} /> : <NoRank />}</td>
                  <td className="py-2">
                    <span className="mr-2 break-all font-medium">{r.name}</span>
                    {side && <Chip label={side.label} tone={side.tone} />}
                    <ScoreBar value={r.total_points} max={top} color={side?.color} />
                  </td>
                  <td className="text-right tabular-nums text-muted-foreground">{r.flags_captured}</td>
                  <td className="px-4 text-right text-xl font-extrabold tabular-nums">{r.total_points}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
