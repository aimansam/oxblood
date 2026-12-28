import { Radio } from 'lucide-react';
import { Link } from 'react-router-dom';
import { useActivity, useDrills, useMe, useScenarios } from '@/api/hooks';
import type { Drill } from '@/api/types';
import { EmptyState } from '@/components/EmptyState';
import { ErrorNote } from '@/components/ErrorNote';
import { PageHeader } from '@/components/PageHeader';
import { Chip } from '@/components/StatusChip';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { cn, formatWhen } from '@/lib/utils';
import { exerciseState, exerciseWhen } from '../exercises/state';
import { currentDrill } from '../mission/next';
import { useWizard } from '../wizard/WizardProvider';
import { blocksRange, countDrills, headline, recentDrills } from './recent';

const TILE = {
  live: 'bg-success text-on-tone',
  scheduled: 'bg-warning text-black',
  completed: 'bg-info text-on-tone',
  plain: 'bg-foreground text-background',
};

function Stat({ label, value, note, failed, tone, to }: { label: string; value: number | undefined; note?: string; failed: boolean; tone: keyof typeof TILE; to: string }) {
  const spoken = [value === undefined ? label : `${label}: ${value}`, note].filter(Boolean).join(', ');
  return (
    <Link to={to} aria-label={spoken} className={cn('rounded-lg p-5 shadow-soft transition-transform hover:-translate-y-0.5', TILE[tone])}>
      <span className="flex flex-wrap justify-between gap-x-2 text-sm font-semibold">
        <span>{label}</span>
        {note && <span>{note}</span>}
      </span>
      {value !== undefined ? (
        <span className="mt-1 block text-6xl font-extrabold leading-none tracking-tight tabular-nums">{value}</span>
      ) : failed ? (
        <span className="mt-2 flex h-12 items-end">Not loaded</span>
      ) : (
        <Skeleton className="mt-2 h-12 w-16 bg-white/30" />
      )}
    </Link>
  );
}

/** The exercise that matters now, where it stands, and the way in. */
function Current({ drill }: { drill: Drill }) {
  const state = exerciseState(drill);
  const page = `/exercises?drill=${drill.id}`;
  const live = drill.status === 'active' || drill.status === 'paused';
  const stuck = blocksRange(drill) && drill.environment_config?.cleanup_status !== 'stopping';
  return (
    <div className="space-y-3">
      <div className="space-y-1">
        <div className="break-words text-lg font-semibold">{drill.title}</div>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-muted-foreground">
          <Chip label={state.label} tone={state.tone} />
          <span>{exerciseWhen(drill)}</span>
        </div>
      </div>
      {state.problem && <p className="break-words">{state.problem}</p>}
      <div className="flex flex-wrap gap-2">
        {live && (
          <Button size="sm" asChild>
            <Link to={`/live/${drill.id}`}>
              <Radio className="h-4 w-4" /> Open live range
            </Link>
          </Button>
        )}
        <Button variant={stuck ? 'primary' : 'outline'} size="sm" asChild>
          <Link to={page}>{stuck ? 'Go to cleanup' : 'View exercise'}</Link>
        </Button>
      </div>
    </div>
  );
}

function Activity() {
  const { data, isError } = useActivity(8);
  if (!data) return isError ? <p className="py-6 text-center text-muted-foreground">Recent activity could not be loaded. Trying again.</p> : <Skeleton className="h-24 w-full" />;
  if (data.length === 0) return <p className="py-6 text-center text-muted-foreground">Nothing has happened yet.</p>;
  return (
    <ul className="divide-y divide-border">
      {data.map((a) => (
        <li key={a.id}>
          <Link to={`/exercises?drill=${a.drill_id}`} className="flex items-start justify-between gap-3 rounded-md px-2 py-2 hover:bg-muted">
            <span className="min-w-0 break-words">
              <span className="font-medium">{a.text}</span>
              <span className="text-muted-foreground">
                {' · '}
                {a.drill_title}
                {a.actor && ` · by ${a.actor}`}
              </span>
              {a.problem && <span className="line-clamp-2 text-xs text-muted-foreground">{a.problem}</span>}
            </span>
            <time className="shrink-0 pt-0.5 text-xs text-muted-foreground">{formatWhen(a.at)}</time>
          </Link>
        </li>
      ))}
    </ul>
  );
}

export function OverviewPage() {
  const wizard = useWizard();
  const me = useMe();
  const isAdmin = me.data?.role === 'admin';
  const drills = useDrills();
  const scenarios = useScenarios();
  const list = drills.data;
  const failed = drills.isError && !list;
  const counts = list && countDrills(list);
  const current = list && currentDrill(list);
  const recent = list ? recentDrills(list, 5) : [];

  return (
    <>
      <PageHeader
        title="Overview"
        description="What is running, what is coming up, and what changed."
        actions={isAdmin ? <Button onClick={() => wizard.open()}>New exercise</Button> : undefined}
      />

      {failed && (
        <div className="mb-6">
          <ErrorNote title="The exercises could not be loaded." error={drills.error} onRetry={() => drills.refetch()} />
        </div>
      )}

      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Stat label="Live" tone="live" to="/exercises" value={counts?.live} note={counts?.paused ? `${counts.paused} paused` : undefined} failed={failed} />
        <Stat label="Scheduled" tone="scheduled" to="/exercises" value={counts?.scheduled} failed={failed} />
        <Stat label="Completed" tone="completed" to="/exercises?view=archive" value={counts?.completed} failed={failed} />
        <Stat label="Organizations" tone="plain" to="/organizations" value={scenarios.data?.length} failed={scenarios.isError} />
      </div>

      {!failed && (
        <div className="mt-6 grid gap-4 lg:grid-cols-2 [&>*]:min-w-0">
          <Card>
            <CardHeader>
              <CardTitle>{headline(current)}</CardTitle>
            </CardHeader>
            <CardContent>
              {!list ? (
                <Skeleton className="h-16 w-full" />
              ) : current ? (
                <Current drill={current} />
              ) : (
                <EmptyState
                  title="Nothing scheduled"
                  hint={isAdmin ? 'Pick an organization and schedule an exercise to get started.' : 'An admin has to create an exercise first.'}
                  action={isAdmin ? <Button onClick={() => wizard.open()}>New exercise</Button> : undefined}
                />
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Recent exercises</CardTitle>
              <Button variant="ghost" size="sm" asChild>
                <Link to="/exercises">All exercises</Link>
              </Button>
            </CardHeader>
            <CardContent className="space-y-1 pt-3">
              {!list ? (
                <Skeleton className="h-24 w-full" />
              ) : recent.length === 0 ? (
                <p className="py-6 text-center text-muted-foreground">No exercises yet.</p>
              ) : (
                recent.map((d) => {
                  const state = exerciseState(d);
                  return (
                    <Link key={d.id} to={`/exercises?drill=${d.id}`} className="flex items-center justify-between gap-3 rounded-md px-2 py-2 hover:bg-muted">
                      <span className="min-w-0">
                        <span className="block truncate font-medium">{d.title}</span>
                        <span className="block text-xs text-muted-foreground">{exerciseWhen(d)}</span>
                      </span>
                      <Chip label={state.label} tone={state.tone} />
                    </Link>
                  );
                })
              )}
            </CardContent>
          </Card>
        </div>
      )}

      <Card className="mt-4" aria-label="Recent activity">
        <CardHeader>
          <CardTitle>Recent activity</CardTitle>
        </CardHeader>
        <CardContent className="pt-3">
          <Activity />
        </CardContent>
      </Card>
    </>
  );
}
