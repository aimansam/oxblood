import { Link, useSearchParams } from 'react-router-dom';
import { useDrills } from '@/api/hooks';
import type { Drill } from '@/api/types';
import { EmptyState } from '@/components/EmptyState';
import { ErrorNote } from '@/components/ErrorNote';
import { PageHeader } from '@/components/PageHeader';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { ExerciseSelect } from '../exercises/ExerciseSelect';
import { RefereeTab } from './RefereeTab';
import { ReportsTab, reportSwitch } from './ReportsTab';
import { RoundsTab } from './RoundsTab';
import { useTeams } from './api';

const live = (d: Drill) => d.status === 'active' || d.status === 'paused';
const team = (d: Drill) => d.drill_type === 'team';

/** The exercise a referee most likely came for: the competition that runs, then the next one. */
const likely = (list: Drill[]) => list.find((d) => team(d) && live(d)) ?? list.find((d) => team(d) && d.status === 'scheduled') ?? list.find(live) ?? list.find(team) ?? list[0];

/** Referee console for a team competition: rounds, the scoreboard and the score ledger. */
export function CompetitionPage() {
  return (
    <>
      <PageHeader title="Competition" description="Run the rounds of a team competition, and give or take points as its referee." />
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
  if (list.length === 0) return <EmptyState title="No exercises yet" hint="Create an exercise as a team competition first, then run its rounds here." />;

  // An address that names an exercise opens that one or none: points must not go to another by mistake.
  const selected = asked === null ? likely(list) : list.find((d) => String(d.id) === asked);
  const tab = ['referee', 'reports'].find((t) => t === params.get('tab')) ?? 'rounds';
  const open = (drill: number | string, next: string) => setParams({ drill: String(drill), tab: next }, { replace: true });

  return (
    <>
      <div className="mb-6 flex flex-wrap items-center gap-3">
        <ExerciseSelect list={list} selected={selected} onPick={(id) => open(id, tab)} note={(d) => (team(d) ? '' : ' · no teams')} />
        {selected && team(selected) && (
          <Button variant="outline" asChild>
            <Link to={`/players?drill=${selected.id}`}>Teams and players</Link>
          </Button>
        )}
      </div>
      {/* By exercise: a half-filled form must not follow to another one. */}
      {selected ? <Console key={selected.id} drill={selected} tab={tab} onTab={(next) => open(selected.id, next)} /> : <EmptyState title="This exercise was not found" hint="It may have been deleted. Choose another one above." />}
    </>
  );
}

function Console({ drill, tab, onTab }: { drill: Drill; tab: string; onTab: (tab: string) => void }) {
  const teams = useTeams(drill.id);
  if (teams.isLoading) return <Skeleton className="h-40 w-full" />;
  if (!teams.data) return <ErrorNote title="The teams could not be loaded." error={teams.error} onRetry={() => void teams.refetch()} />;
  if (teams.data.length < 2) {
    const early = drill.status === 'scheduled';
    return (
      <div className="space-y-6">
        <EmptyState
          title="This exercise has no teams"
          hint={early ? 'It is plain Red against Blue. Create teams on the Players page to play it in rounds.' : 'It is plain Red against Blue, so it has no rounds. Teams can only be created before an exercise starts.'}
          action={
            early && (
              <Button asChild>
                <Link to={`/players?drill=${drill.id}`}>Create teams</Link>
              </Button>
            )
          }
        />
        {/* Without teams there are no tabs, but Blue still writes a report to mark. */}
        {reportSwitch(drill) && <ReportsTab drillId={drill.id} />}
      </div>
    );
  }
  return (
    <Tabs value={tab} onValueChange={onTab}>
      <TabsList className="mb-6">
        <TabsTrigger value="rounds">Rounds</TabsTrigger>
        <TabsTrigger value="referee">Scoreboard and referee</TabsTrigger>
        <TabsTrigger value="reports">Reports</TabsTrigger>
      </TabsList>
      <TabsContent value="rounds">
        <RoundsTab drill={drill} teams={teams.data} />
      </TabsContent>
      <TabsContent value="referee">
        <RefereeTab drillId={drill.id} teams={teams.data} />
      </TabsContent>
      <TabsContent value="reports">
        <ReportsTab drillId={drill.id} />
      </TabsContent>
    </Tabs>
  );
}
