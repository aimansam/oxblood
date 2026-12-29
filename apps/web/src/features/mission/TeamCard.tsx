import { ErrorNote } from '@/components/ErrorNote';
import { Skeleton } from '@/components/ui/skeleton';
import { cn } from '@/lib/utils';
import { ScoreboardView } from '../competition/ScoreboardView';
import { useMyTeam, useScoreboard } from '../competition/api';
import type { Mission } from './api';
import { sideName } from './describe';

/** The player's team and the standings. */
export function TeamCard({ mission, me }: { mission: Mission; me?: string }) {
  const mine = useMyTeam(mission.id);
  const board = useScoreboard(mission.id);
  const team = mine.data?.team;
  const captain = team?.members.find((m) => m.user_id === team.captain_user_id)?.sub;
  const round = mine.data?.round;

  return (
    <section aria-label="Your team" className="space-y-3 rounded-lg border border-border bg-card p-4">
      {!mine.data && (mine.isError ? <ErrorNote title="Your team could not be loaded." error={mine.error} onRetry={() => void mine.refetch()} /> : <Skeleton className="h-10 w-full" />)}
      {team && (
        <>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="flex items-center gap-2 font-semibold">
              <span className="h-2.5 w-2.5 rounded-full" style={{ background: team.color ?? 'currentColor' }} aria-hidden />
              {team.name}
            </h2>
            {round && mission.side && (
              <span className={cn('text-sm font-semibold', mission.side === 'red' ? 'text-danger' : 'text-info')}>
                {round.name}: you play {sideName(mission.side)}
              </span>
            )}
          </div>
          <p className="break-words text-muted-foreground">{team.members.map((m) => (m.user_id === team.captain_user_id ? `${m.sub} (captain)` : m.sub)).join(', ')}</p>
          {mission.side === 'blue' && captain && <p className="text-muted-foreground">{captain === me ? 'You are the captain: you submit the answers for Blue.' : `Your captain, ${captain}, submits the answers for Blue.`}</p>}
        </>
      )}
      {!board.data && board.isError && <ErrorNote title="The scoreboard could not be loaded." error={board.error} onRetry={() => void board.refetch()} />}
      {board.data && board.data.teams.length > 0 && <ScoreboardView board={board.data} highlightTeamId={team?.id} />}
    </section>
  );
}
