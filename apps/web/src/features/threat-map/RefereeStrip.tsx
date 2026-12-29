import { cn } from '@/lib/utils';
import { formatSeconds, useNow } from '@/lib/useNow';
import { roundSeconds, useFlagRotation, useMatchMode, useRangeReset, useRounds, useTeams } from '../competition/api';

const RESET = { resetting: 'Resetting the range…', ready: 'Range was reset', failed: 'Range could not be reset' };

/** One line for operators: round clock, range reset, flag planting and (separate matches) which range copy is shown. */
export function RefereeStrip({
  drillId,
  match,
  onMatch,
}: {
  drillId: number;
  match: number;
  onMatch: (n: number) => void;
}) {
  const schedule = useRounds(drillId);
  const rounds = schedule.data ?? [];
  const teams = useTeams(drillId).data ?? [];
  const reset = useRangeReset(drillId).data;
  const rotation = useFlagRotation(drillId).data;
  const mode = useMatchMode(drillId).data;
  const now = useNow();
  if (teams.length === 0 && rounds.length === 0) return null;
  const active = rounds.find((r) => r.status === 'active');
  const copies = mode === 'separate' ? Math.max(...teams.map((t) => t.match_number), 1) : 1;
  const chip = 'rounded-md border border-border px-2 py-1 text-xs';
  const bad = (s?: string) => s === 'failed' || s === 'partial';

  return (
    <div role="region" aria-label="Referee status" className="flex flex-wrap items-center gap-2 rounded-lg border border-border bg-card p-3">
      <span className={chip}>
        {active ? (
          <>
            {active.name} · <span className="tabular-nums">{formatSeconds(roundSeconds(active, schedule.dataUpdatedAt, now))}</span>
          </>
        ) : (
          'No round running'
        )}
      </span>
      {reset && (
        <span className={cn(chip, reset.status === 'failed' && 'border-danger text-danger', reset.status === 'resetting' && 'border-warning')}>
          {RESET[reset.status]}
        </span>
      )}
      {rotation && rotation.status !== 'skipped' && (
        <span className={cn(chip, bad(rotation.status) && 'border-warning')} title={rotation.failed.map((f) => `${f.flag}: ${f.error}`).join('\n')}>
          Round {rotation.round} flags: {rotation.status === 'failed' ? 'could not be planted' : `${rotation.rotated.length} planted${rotation.status === 'partial' ? `, ${rotation.failed.length} not` : ''}`}
        </span>
      )}
      {copies > 1 && (
        <span role="group" aria-label="Range copy" className={cn(chip, 'flex items-center gap-1')}>
          {Array.from({ length: copies }, (_, i) => i + 1).map((n) => (
            <button key={n} type="button" aria-pressed={match === n} className={cn('rounded px-1.5', match === n ? 'bg-primary text-primary-foreground' : 'hover:bg-muted')} onClick={() => onMatch(n)}>
              Match {n}
            </button>
          ))}
        </span>
      )}
    </div>
  );
}
