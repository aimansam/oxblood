import { Maximize, Snowflake, X } from 'lucide-react';
import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useDrills } from '@/api/hooks';
import type { Drill } from '@/api/types';
import { EmptyState } from '@/components/EmptyState';
import { ErrorNote } from '@/components/ErrorNote';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { formatWhen } from '@/lib/utils';
import { type Scoreboard, players as playerCount } from '../competition/api';
import { hasScored } from '../competition/ScoreboardView';
import { SIDES, sideOf } from './PlayersBoard';
import { Situation } from './Situation';
import { type PlayerRow, hasResult, useStandings } from './api';
import { boardDrill, sideTotals } from './summary';

/** How many places fit on a screen that is read from the back of a room. */
const PLACES = 10;

/** The scoreboard for a projector. It only ever shows what the players may see. */
export function ScoreboardScreen() {
  const drills = useDrills();
  const [params] = useSearchParams();
  const asked = params.get('drill');
  const list = drills.data ?? [];
  const drill = asked === null ? boardDrill(list.filter((d) => d.status !== 'cancelled')) : list.find((d) => String(d.id) === asked);
  return (
    <main className="flex h-full flex-col gap-[2vmin] overflow-y-auto bg-background p-[3vmin] leading-normal">
      <header className="flex items-start justify-between gap-4">
        <h1 className="min-w-0 break-words text-[clamp(1.5rem,5vmin,4.5rem)] font-extrabold leading-tight tracking-tight">{drill?.title ?? 'Scoreboard'}</h1>
        <Controls drillId={drill?.id} />
      </header>
      {drill ? (
        <Standings key={drill.id} drill={drill} />
      ) : drills.isLoading ? (
        <Skeleton className="w-full flex-1" />
      ) : drills.data ? (
        <EmptyState title={asked === null ? 'No exercises yet' : 'This exercise was not found'} />
      ) : (
        <ErrorNote title="The exercises could not be loaded." error={drills.error} onRetry={() => void drills.refetch()} />
      )}
    </main>
  );
}

/** Gone in full screen, where Escape leads back. */
function Controls({ drillId }: { drillId: number | undefined }) {
  const [full, setFull] = useState(() => Boolean(document.fullscreenElement));
  useEffect(() => {
    const changed = () => setFull(Boolean(document.fullscreenElement));
    document.addEventListener('fullscreenchange', changed);
    return () => document.removeEventListener('fullscreenchange', changed);
  }, []);
  if (full) return null;
  return (
    <div className="flex shrink-0 items-center gap-2">
      {document.fullscreenEnabled && (
        <Button variant="secondary" onClick={() => void document.documentElement.requestFullscreen().catch(() => undefined)}>
          <Maximize className="h-4 w-4" aria-hidden /> Full screen
        </Button>
      )}
      <Button variant="ghost" size="icon" asChild>
        <Link to={drillId ? `/scoreboard?drill=${drillId}` : '/scoreboard'} aria-label="Close the big screen" title="Close">
          <X className="h-5 w-5" />
        </Link>
      </Button>
    </div>
  );
}

function Standings({ drill }: { drill: Drill }) {
  const { board, players, ready, readAt, updatedAt, error, retry } = useStandings(drill.id);
  if (!ready || !board) return error ? <ErrorNote title="The scoreboard could not be loaded." error={error} onRetry={retry} /> : <Skeleton className="w-full flex-1" />;
  const places = players ? playerPlaces(players) : teamPlaces(board);
  const top = Math.max(0, ...places.map((p) => p.points));
  const more = places.length - PLACES;
  return (
    <>
      <div className="flex flex-wrap items-center gap-x-[3vmin] gap-y-2 text-[clamp(0.875rem,2.4vmin,2rem)] [&_span]:text-[length:inherit] [&_span]:leading-normal">
        <Situation drill={drill} board={board} readAt={readAt} />
        {error && <span className="text-danger">Not refreshing. Points of {formatWhen(new Date(updatedAt).toISOString(), { timeStyle: 'short' })}.</span>}
      </div>
      {board.frozen && (
        <p role="status" className="flex items-center gap-3 rounded-2xl border border-info/40 bg-info/10 px-[2vmin] py-[1vmin] text-[clamp(0.875rem,2.4vmin,2rem)]">
          <Snowflake className="h-[1.2em] w-[1.2em] shrink-0 text-info" aria-hidden /> The scoreboard is frozen. Final points are revealed when the round ends.
        </p>
      )}
      {players && players.length > 0 && (
        <div className="grid grid-cols-2 gap-[2vmin]">
          {sideTotals(players).map((s) => (
            <div key={s.side} className="flex items-baseline justify-between rounded-2xl bg-muted px-[2vmin] py-[1vmin] text-[clamp(1.25rem,4vmin,3.5rem)] font-extrabold" style={{ borderLeft: `1vmin solid ${SIDES[s.side].color}` }}>
              <span>{SIDES[s.side].label}</span>
              <span className="tabular-nums">{s.points}</span>
            </div>
          ))}
        </div>
      )}
      {places.length === 0 && <EmptyState title="No players yet" />}
      <ol aria-label="Standings" className="flex min-h-0 flex-1 flex-col gap-[1vmin]">
        {places.slice(0, PLACES).map((p) => (
          <li key={p.id} className="relative flex max-h-[14vh] min-h-[2.75rem] flex-1 items-center gap-[2vmin] overflow-hidden rounded-2xl bg-muted px-[2vmin] text-[clamp(1.125rem,4vmin,3.5rem)] font-bold">
            <span aria-hidden className="absolute inset-y-0 left-0 opacity-20" style={{ width: `${top > 0 && p.points > 0 ? (p.points / top) * 100 : 0}%`, background: p.color }} />
            <span className="relative w-[2.5ch] shrink-0 text-center tabular-nums">{p.rank ?? '–'}</span>
            <span aria-hidden className="relative h-[0.6em] w-[0.6em] shrink-0 rounded-full" style={{ background: p.color }} />
            <span className="relative min-w-0 flex-1 truncate">
              {p.name} <span className="text-[0.5em] font-medium text-muted-foreground">{p.note}</span>
            </span>
            <span className="relative shrink-0 font-extrabold tabular-nums">{p.points}</span>
          </li>
        ))}
      </ol>
      {more > 0 && <p className="text-[clamp(0.875rem,2vmin,1.5rem)] text-muted-foreground">and {playerCount(more).replace(' ', ' more ')}</p>}
    </>
  );
}

interface Place {
  id: number;
  rank: number | null;
  name: string;
  note: string;
  points: number;
  color: string;
}

const teamPlaces = (board: Scoreboard): Place[] =>
  board.teams.map((t) => ({ id: t.team_id, rank: hasScored(t) ? t.rank : null, name: t.name, note: playerCount(t.members ?? 0), points: t.total, color: t.color ?? 'hsl(var(--primary))' }));

const playerPlaces = (rows: PlayerRow[]): Place[] =>
  rows.map((r) => {
    const side = sideOf(r);
    return { id: r.user_id, rank: hasResult(r) ? r.rank : null, name: r.name, note: side?.label ?? '', points: r.total_points, color: side?.color ?? 'hsl(var(--primary))' };
  });
