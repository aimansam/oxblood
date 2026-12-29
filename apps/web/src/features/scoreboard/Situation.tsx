import type { Drill } from '@/api/types';
import { StatusChip } from '@/components/StatusChip';
import { formatSeconds, useNow } from '@/lib/useNow';
import { formatWhen } from '@/lib/utils';
import { type Scoreboard, activeRound, roundSeconds, useRounds } from '../competition/api';
import { durationText } from '../reports/summary';
import { readClock } from '../threat-map/clock';
import { progress } from './summary';

/** Whether the exercise runs, which round it is in, and the time played. */
export function Situation({ drill, board, readAt }: { drill: Drill; board: Scoreboard; readAt: number }) {
  const schedule = useRounds(board.teams.length > 0 ? drill.id : null);
  const now = useNow();
  const over = drill.status === 'completed' || drill.status === 'cancelled';
  const round = over ? undefined : activeRound(schedule.data);
  const clock = readClock(board.clock, readAt, now);
  const words = progress(drill.status, schedule.data ?? []);
  return (
    <div role="group" aria-label="Exercise status" className="flex flex-wrap items-center gap-x-3 gap-y-1">
      <StatusChip status={drill.status} />
      {words && (
        <span className="font-semibold">
          {words}
          {round?.played_seconds != null && <span className="tabular-nums"> · {formatSeconds(roundSeconds(round, schedule.dataUpdatedAt, now))}</span>}
        </span>
      )}
      {clock && !over && (
        <span className="tabular-nums text-muted-foreground">
          {formatSeconds(clock.played)} played{board.clock?.limit_seconds ? ` of ${formatSeconds(board.clock.limit_seconds)}` : ''}
        </span>
      )}
      {over && (
        <span className="text-muted-foreground">
          {clock && `played ${durationText(clock.played)}`}
          {clock && drill.actual_end_at && ' · '}
          {drill.actual_end_at && `ended ${formatWhen(drill.actual_end_at)}`}
        </span>
      )}
    </div>
  );
}
