import { MonitorPlay } from 'lucide-react';
import { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useDrills } from '@/api/hooks';
import type { Drill } from '@/api/types';
import { EmptyState } from '@/components/EmptyState';
import { ErrorNote } from '@/components/ErrorNote';
import { PageHeader } from '@/components/PageHeader';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { formatWhen } from '@/lib/utils';
import { ScoreboardView } from '../competition/ScoreboardView';
import { useScoreboard } from '../competition/api';
import { ExerciseSelect } from '../exercises/ExerciseSelect';
import { PlayersBoard } from './PlayersBoard';
import { Situation } from './Situation';
import { useStandings } from './api';
import { boardDrill, freezeOf } from './summary';

/** The points of one exercise, as its players see them. */
export function ScoreboardPage() {
  return (
    <>
      <PageHeader title="Scoreboard" description="Who leads, as the players see it. Put it on a big screen for the room." />
      <Exercises />
    </>
  );
}

function Exercises() {
  const drills = useDrills();
  const [params, setParams] = useSearchParams();

  if (drills.isLoading) return <Skeleton className="h-64 w-full" />;
  if (!drills.data) return <ErrorNote title="The exercises could not be loaded." error={drills.error} onRetry={() => void drills.refetch()} />;
  const asked = params.get('drill');
  const list = drills.data.filter((d) => d.status !== 'cancelled' || String(d.id) === asked);
  if (list.length === 0) return <EmptyState title="No exercises yet" hint="Create an exercise first. Its points appear here once it runs." />;

  const drill = asked === null ? boardDrill(list) : list.find((d) => String(d.id) === asked);
  return (
    <>
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <ExerciseSelect list={list} selected={drill} onPick={(id) => setParams({ drill: id }, { replace: true })} />
        {drill && <Links drill={drill} />}
      </div>
      {drill ? <Board key={drill.id} drill={drill} /> : <EmptyState title="This exercise was not found" hint="It may have been deleted. Choose another one above." />}
    </>
  );
}

function Links({ drill }: { drill: Drill }) {
  const live = drill.status === 'active' || drill.status === 'paused';
  const more = [
    drill.drill_type === 'team' && drill.status !== 'cancelled' && { to: `/competition?drill=${drill.id}`, label: 'Competition' },
    live && { to: `/live/${drill.id}`, label: 'Live range' },
    !live && drill.status !== 'scheduled' && drill.actual_start_at && { to: `/reports/${drill.id}`, label: 'Report' },
  ].filter((l): l is { to: string; label: string } => Boolean(l));
  return (
    <>
      <Button asChild>
        <Link to={`/scoreboard/screen?drill=${drill.id}`}>
          <MonitorPlay className="h-4 w-4" aria-hidden /> Big screen
        </Link>
      </Button>
      {more.map((l) => (
        <Button key={l.to} variant="outline" asChild>
          <Link to={l.to}>{l.label}</Link>
        </Button>
      ))}
    </>
  );
}

function Board({ drill }: { drill: Drill }) {
  const { board, players, ready, readAt, error, retry } = useStandings(drill.id);
  // The freeze during which this referee asked for the live points: they are hidden again at the next one.
  const [peek, setPeek] = useState<string | null>(null);
  const freeze = freezeOf(board);
  const peeking = freeze !== null && freeze.key === peek;

  if (!ready || !board) return error ? <ErrorNote title="The scoreboard could not be loaded." error={error} onRetry={retry} /> : <Skeleton className="h-64 w-full" />;
  return (
    <div className="space-y-4">
      {error && <ErrorNote title="Could not refresh, so these points may be out of date." error={error} onRetry={retry} />}
      <Situation drill={drill} board={board} readAt={readAt} />
      {players ? (
        players.length > 0 ? (
          <PlayersBoard rows={players} />
        ) : (
          <NoPlayers drill={drill} />
        )
      ) : peeking ? (
        <LivePoints drillId={drill.id} since={freeze.at} onHide={() => setPeek(null)} />
      ) : (
        <ScoreboardView
          board={board}
          openPlayers
          frozenAction={
            freeze && (
              <Button size="sm" variant="outline" onClick={() => setPeek(freeze.key)}>
                Show live points
              </Button>
            )
          }
        />
      )}
    </div>
  );
}

/** What the players cannot see during a freeze. Only on request, never on the big screen. */
function LivePoints({ drillId, since, onHide }: { drillId: number; since: string; onHide: () => void }) {
  const live = useScoreboard(drillId);
  return (
    <div className="space-y-4">
      <div role="status" className="flex flex-wrap items-center gap-3 rounded-2xl border border-warning bg-warning/10 px-3 py-2">
        <span className="min-w-0 flex-1 basis-56">
          <b className="font-semibold">These are the live points.</b> Players still see the points of {formatWhen(since)}, so do not show this on a shared screen.
        </span>
        <Button size="sm" variant="outline" onClick={onHide}>
          Hide live points
        </Button>
      </div>
      {live.isError && <ErrorNote title={live.data ? 'Could not refresh, so these points may be out of date.' : 'The live points could not be loaded.'} error={live.error} onRetry={() => void live.refetch()} />}
      {live.data ? <ScoreboardView board={live.data} openPlayers /> : !live.isError && <Skeleton className="h-64 w-full" />}
    </div>
  );
}

function NoPlayers({ drill }: { drill: Drill }) {
  if (drill.status === 'completed' || drill.status === 'cancelled') return <EmptyState title="Nobody took part in this exercise" />;
  return (
    <EmptyState
      title="This exercise has no players yet"
      action={
        <Button asChild>
          <Link to={`/players?drill=${drill.id}`}>Add players</Link>
        </Button>
      }
    />
  );
}
