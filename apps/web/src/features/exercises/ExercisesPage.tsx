import { useQuery } from '@tanstack/react-query';
import { ArrowLeft, Radio, X } from 'lucide-react';
import { useEffect, useRef } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { drillsApi } from '@/api/drills';
import { ApiError, errorText } from '@/api/errors';
import { useDrills, useMe } from '@/api/hooks';
import { EmptyState } from '@/components/EmptyState';
import { ErrorNote } from '@/components/ErrorNote';
import { PageHeader } from '@/components/PageHeader';
import { Chip } from '@/components/StatusChip';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';
import { cn, formatWhen } from '@/lib/utils';
import { useWizard } from '../wizard/WizardProvider';
import { ExerciseActions } from './ExerciseActions';
import { type Drill, type View, filterDrills, viewOf } from './filter';
import { exerciseState, exerciseWhen } from './state';

const isLive = (drill: Drill) => drill.status === 'active' || drill.status === 'paused';

function Detail({ drill, onClose }: { drill: Drill; onClose: () => void }) {
  const state = exerciseState(drill);
  const live = isLive(drill);
  const finished = viewOf(drill) === 'archive';
  const rows: [string, string][] = [
    ['Format', drill.drill_type === 'team' ? 'Team competition' : 'Free play'],
    ['Participants', drill.max_participants ? `${drill.max_participants} seats` : '—'],
    ['Duration', drill.duration_limit_minutes ? `${drill.duration_limit_minutes} min` : 'No time limit'],
    ['Range', state.range],
    ['Created', formatWhen(drill.created_at)],
  ];
  if (drill.scheduled_start_at) rows.push(['Planned for', formatWhen(drill.scheduled_start_at)]);
  if (drill.actual_start_at) rows.push(['Started', formatWhen(drill.actual_start_at)]);
  if (drill.actual_end_at) rows.push(['Ended', formatWhen(drill.actual_end_at)]);
  if (drill.run_owner) rows.push(['Run by', drill.run_owner]);
  const card = useRef<HTMLDivElement>(null);
  // Small screens show the details in place of the list, which may have been scrolled far down.
  useEffect(() => {
    if (!window.matchMedia('(min-width: 1024px)').matches) card.current?.scrollIntoView({ block: 'start' });
  }, []);
  return (
    <div ref={card} className="min-w-0 scroll-mt-6">
      <Button variant="ghost" size="sm" className="mb-2 -ml-2 lg:hidden" onClick={onClose}>
        <ArrowLeft className="h-4 w-4" /> All exercises
      </Button>
      <Card aria-label={`Exercise ${drill.title}`}>
        <CardContent className="space-y-4">
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0">
              <div className="text-xs uppercase tracking-wide text-muted-foreground">Run #{drill.id}</div>
              <h2 className="break-words text-lg font-semibold">{drill.title}</h2>
            </div>
            <Button variant="ghost" size="icon" className="max-lg:hidden" onClick={onClose} aria-label="Close details">
              <X className="h-4 w-4" />
            </Button>
          </div>
          <Chip label={state.label} tone={state.tone} />
          {state.problem && (
            <p role="status" className="break-words rounded-md border border-danger/40 bg-danger/10 p-2 text-xs text-danger">
              {state.problem}
            </p>
          )}
          {live && (
            <Button className="w-full" asChild>
              <Link to={`/live/${drill.id}`}>
                <Radio className="h-4 w-4" /> Open live range
              </Link>
            </Button>
          )}
          <p className="break-words text-muted-foreground">{drill.description || 'No mission description.'}</p>
          <dl className="divide-y divide-border">
            {rows.map(([k, v]) => (
              <div key={k} className="flex justify-between gap-4 py-2">
                <dt className="shrink-0 text-muted-foreground">{k}</dt>
                <dd className="min-w-0 break-words text-right">{v}</dd>
              </div>
            ))}
          </dl>
          <ExerciseActions drill={drill} onRemoved={onClose} />
          <div className="flex flex-wrap gap-2 [&>*]:flex-1">
            {!live && !finished && (
              <Button variant="outline" asChild>
                <Link to={`/live/${drill.id}`}>Open live range</Link>
              </Button>
            )}
            {finished && drill.actual_start_at && (
              <Button variant="outline" asChild>
                <Link to={`/reports/${drill.id}`}>Open report</Link>
              </Button>
            )}
            <Button variant="outline" asChild>
              <Link to={`/players?drill=${drill.id}`}>Players</Link>
            </Button>
            {drill.status !== 'cancelled' && (
              <Button variant="outline" className="basis-full" asChild>
                <Link to={`/competition?drill=${drill.id}`}>Competition: rounds and referee</Link>
              </Button>
            )}
          </div>
        </CardContent>
      </Card>
    </div>
  );
}

/** A link to an exercise that is not in the list: ask the server before saying it is gone. */
function Missing({ id, onClose }: { id: number; onClose: () => void }) {
  const found = useQuery({ queryKey: ['drill', id], queryFn: () => drillsApi.get(id), retry: false });
  if (!found.isError) return null;
  const gone = found.error instanceof ApiError && found.error.status === 404;
  return (
    <div role="status" className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-warning/40 bg-warning/10 px-4 py-3">
      <span>{gone ? `Exercise #${id} does not exist. It may have been deleted.` : `Could not open exercise #${id}: ${errorText(found.error)}`}</span>
      <Button variant="outline" size="sm" onClick={onClose}>
        Dismiss
      </Button>
    </div>
  );
}

export function ExercisesPage() {
  const wizard = useWizard();
  const [params, setParams] = useSearchParams();
  const { data, isLoading, isError, error, refetch } = useDrills();
  const query = params.get('q') ?? '';
  const selectedId = Number(params.get('drill')) || null;
  const isAdmin = useMe().data?.role === 'admin';
  const selected = data?.find((d) => d.id === selectedId);
  // The open exercise decides the tab: a link to a finished one, or stopping one, shows it where it is listed.
  const view: View = selected ? viewOf(selected) : params.get('view') === 'archive' ? 'archive' : 'operations';

  const update = (patch: Record<string, string | null>, replace = true) => {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(patch)) {
      if (v) next.set(k, v);
      else next.delete(k);
    }
    setParams(next, { replace });
  };

  const rows = data ? filterDrills(data, view, query) : [];
  // Opening from the list adds a history step, so the phone's Back button returns to the list.
  const open = (id: number) => update({ drill: String(id) }, selected !== undefined);
  const close = () => update({ drill: null, view: view === 'archive' ? 'archive' : null });

  return (
    <>
      <PageHeader
        title="Exercises"
        description="Prepare, run and review exercises."
        actions={isAdmin ? <Button onClick={() => wizard.open()}>New exercise</Button> : undefined}
      />

      <div className={cn('mb-4 flex flex-wrap items-center justify-between gap-3', selected && 'max-lg:hidden')}>
        <div role="tablist" aria-label="View" className="inline-flex rounded-md bg-muted p-1">
          {(['operations', 'archive'] as const).map((v) => (
            <button
              key={v}
              role="tab"
              aria-selected={view === v}
              onClick={() => update({ view: v === 'operations' ? null : v, drill: null })}
              className={cn('rounded-full px-4 py-1.5 font-semibold capitalize', view === v ? 'bg-card shadow-soft' : 'text-muted-foreground')}
            >
              {v}
            </button>
          ))}
        </div>
        <Input
          className="max-w-xs"
          placeholder="Find an exercise"
          aria-label="Find an exercise"
          value={query}
          onChange={(e) => update({ q: e.target.value || null })}
        />
      </div>

      {isError && <ErrorNote error={error} onRetry={() => refetch()} />}
      {data && selectedId !== null && !selected && <Missing key={selectedId} id={selectedId} onClose={close} />}

      <div className={cn('grid gap-4', selected && 'lg:grid-cols-[1fr_22rem]')}>
        <div className={cn('min-w-0', selected && 'max-lg:hidden')}>
          {isLoading ? (
            <div className="space-y-2">
              <Skeleton className="h-12 w-full" />
              <Skeleton className="h-12 w-full" />
              <Skeleton className="h-12 w-full" />
            </div>
          ) : rows.length === 0 ? (
            <EmptyState
              title={query ? 'No exercises match your search' : view === 'archive' ? 'Nothing in the archive' : 'Nothing planned or running'}
              hint={query ? 'Try a different name.' : view === 'archive' ? 'Finished and cancelled exercises are kept here.' : 'Finished exercises are in the archive.'}
            />
          ) : (
            <ul className="divide-y divide-border overflow-hidden rounded-lg border border-border">
              {rows.map((d) => (
                <li key={d.id} className={cn('flex flex-wrap items-center hover:bg-muted', d.id === selectedId && 'bg-muted')}>
                  <button onClick={() => open(d.id)} aria-current={d.id === selectedId} className="flex min-w-0 flex-1 basis-64 items-center justify-between gap-3 px-4 py-3 text-left">
                    <div className="min-w-0">
                      <div className="truncate font-medium">{d.title}</div>
                      <div className="text-xs text-muted-foreground">
                        Run #{d.id} · {exerciseWhen(d)}
                      </div>
                    </div>
                    <Chip label={exerciseState(d).label} tone={exerciseState(d).tone} />
                  </button>
                  {isLive(d) && !selected && (
                    <Button size="sm" className="mr-4 max-sm:mb-3 max-sm:ml-4 max-sm:flex-1" asChild>
                      <Link to={`/live/${d.id}`}>
                        <Radio className="h-4 w-4" /> Open live range
                      </Link>
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
        {selected && <Detail key={selected.id} drill={selected} onClose={close} />}
      </div>
    </>
  );
}
