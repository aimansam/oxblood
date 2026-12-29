import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { toast } from 'sonner';
import { errorText } from '@/api/errors';
import { useDrills, useMe } from '@/api/hooks';
import type { Drill } from '@/api/types';
import { EmptyState } from '@/components/EmptyState';
import { ErrorNote } from '@/components/ErrorNote';
import { PageHeader } from '@/components/PageHeader';
import { drillStatusTone } from '@/components/StatusChip';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Select } from '@/components/ui/field';
import { Skeleton } from '@/components/ui/skeleton';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { competitionApi, teamSides, useRounds, useTeams } from '../competition/api';
import { useRoster } from '../teams/api';
import { AccountsNotice, FinalRoster, finalRoster } from './AccountsNotice';
import { AddPlayers, type TeamTarget } from './AddPlayers';
import { AllPlayers } from './AllPlayers';
import { useNewPasswords, useNewPasswordsOf } from './newPasswords';
import { Progress } from './Progress';
import { SideRoster } from './SideRoster';
import { TeamRoster } from './TeamRoster';

/** Every player, or the players of one exercise. Links with ?drill= open that exercise. */
export function PlayersPage() {
  const [params, setParams] = useSearchParams();
  const view = params.get('view') ?? (params.has('drill') ? 'exercise' : 'all');
  // Once opened, the exercise tab stays mounted, so names typed there survive a look at the full list.
  const [opened, setOpened] = useState(false);
  if (view === 'exercise' && !opened) setOpened(true);

  const show = (next: string) => {
    const drill = params.get('drill');
    setParams({ ...(drill ? { drill } : {}), ...(next === 'exercise' && drill ? {} : { view: next }) }, { replace: true });
  };
  return (
    <>
      <PageHeader title="Players" description="Everyone who can play, and who is in which exercise. Add players, place them in teams, or give someone a new password." />
      <Tabs value={view} onValueChange={show}>
        <TabsList className="mb-6">
          <TabsTrigger value="all">All players</TabsTrigger>
          <TabsTrigger value="exercise">By exercise</TabsTrigger>
        </TabsList>
        <TabsContent value="all">
          <AllPlayers />
        </TabsContent>
        <TabsContent value="exercise" forceMount={opened || undefined} className="data-[state=inactive]:hidden">
          <ExercisePlayers />
        </TabsContent>
      </Tabs>
    </>
  );
}

/** Everyone in one exercise: how full it is, who is where, how to add people, and what happens to their accounts. */
function ExercisePlayers() {
  const drills = useDrills();
  const [params, setParams] = useSearchParams();
  const pending = useNewPasswords();
  const list = drills.data ?? [];
  const open = (id: number | string) => setParams({ drill: String(id) }, { replace: true });

  if (drills.isLoading) return <Skeleton className="h-64 w-full" />;
  if (!drills.data) return <ErrorNote title="The exercises could not be loaded." error={drills.error} onRetry={() => void drills.refetch()} />;
  if (list.length === 0) return <EmptyState title="No exercises are available yet" hint="Create an exercise first, then add its players here." />;

  const asked = params.get('drill');
  // An address that names an exercise opens that one or none: people must not be added to another by mistake.
  const selected = asked === null ? (list.find((d) => d.status === 'scheduled') ?? list[0]) : list.find((d) => String(d.id) === asked);
  const elsewhere = [...pending].filter(([id, batch]) => id !== selected?.id && !batch.saved).map(([id, batch]) => ({ id, count: batch.players.length, title: list.find((d) => d.id === id)?.title ?? `Exercise ${id}` }));

  return (
    <>
      <div className="mb-6 max-w-md">
        <Select aria-label="Exercise" value={selected?.id ?? ''} onChange={(e) => open(e.target.value)}>
          {!selected && <option value="">Choose an exercise…</option>}
          {list.map((d) => (
            <option key={d.id} value={d.id}>
              {d.title} #{d.id} · {drillStatusTone(d.status).label.toLowerCase()}
            </option>
          ))}
        </Select>
      </div>
      {elsewhere.map((e) => (
        <p key={e.id} role="status" className="mb-4 rounded-md border border-warning bg-warning/10 px-3 py-2">
          {e.count} new password{e.count === 1 ? '' : 's'} for {e.title} {e.count === 1 ? 'is' : 'are'} not copied or downloaded yet.{' '}
          <button className="font-medium underline underline-offset-2" onClick={() => open(e.id)}>
            Show {e.count === 1 ? 'it' : 'them'}
          </button>
        </p>
      ))}
      {selected ? <Roster key={selected.id} drill={selected} startAdding={params.has('add')} /> : <EmptyState title="This exercise was not found" hint="It may have been deleted. Choose another one above." />}
    </>
  );
}

function Roster({ drill, startAdding }: { drill: Drill; startAdding: boolean }) {
  const drillId = drill.id;
  const me = useMe();
  const roster = useRoster(drillId);
  const teams = useTeams(drillId);
  const rounds = useRounds(drillId);
  const created = useNewPasswordsOf(drillId).players.length;
  // Until someone opens or closes it: open while the exercise is empty or there are passwords to hand out.
  const [adding, setAdding] = useState<boolean | null>(startAdding || null);

  if (roster.isLoading || teams.isLoading) return <Skeleton className="h-64 w-full" />;
  // An empty roster and one that did not load must not look alike: the first invites changes.
  const failed = !roster.data ? roster : !teams.data ? teams : null;
  if (failed || !roster.data || !teams.data) return <ErrorNote title="The players could not be loaded." error={failed?.error} onRetry={() => void Promise.all([roster.refetch(), teams.refetch()])} />;

  const status = String(drill.status);
  const editable = ['scheduled', 'active', 'paused'].includes(status);
  const live = status === 'active' || status === 'paused';
  const env = (drill.environment_config ?? {}) as Record<string, unknown>;
  const gone = finalRoster(env);
  const people = roster.data.participants;
  const teamList = teams.data;
  const seats = drill.max_participants ?? 10;
  const full = people.length >= seats;
  const sideOf = (side: string) => people.filter((p) => String(p.role).toLowerCase() === side).length + (editable ? 0 : gone.filter((r) => r.side === side).length);
  const sides = teamSides(teamList, rounds.data);
  const targets: TeamTarget[] = teamList.map((t) => ({ id: t.id, name: t.name, members: t.member_count, side: sides[t.id] ?? 'red' }));
  const showAdd = created > 0 || (adding ?? people.length === 0);

  return (
    <>
      <Progress
        status={status}
        enrolled={people.length + (editable ? 0 : gone.length)}
        max={seats}
        red={sideOf('red')}
        blue={sideOf('blue')}
        teams={teamList.map((t) => ({ id: t.id, name: t.name, color: t.color, members: t.member_count }))}
      />

      {editable ? (
        <>
          {!showAdd && (
            <Button className="mb-4" onClick={() => setAdding(true)}>
              Add players
            </Button>
          )}
          {/* Hidden, not removed: names typed so far stay. */}
          <div hidden={!showAdd} onFocus={() => adding === null && setAdding(true)}>
            <AddPlayers
              drillId={drillId}
              title={drill.title}
              teams={targets}
              maxParticipants={seats}
              enrolled={people.length}
              accountsKept={Boolean(env.keep_accounts)}
              onClose={people.length > 0 && created === 0 ? () => setAdding(false) : undefined}
            />
          </div>
        </>
      ) : (
        <p className="mb-4 text-muted-foreground">This exercise is over, so its players can no longer be changed.</p>
      )}

      {teamList.length > 0 ? (
        <TeamRoster drillId={drillId} scheduled={status === 'scheduled'} rosterEditable={editable} live={live} full={full} />
      ) : (
        (editable || people.length > 0) && <SideRoster drillId={drillId} rosterEditable={editable} live={live} full={full} />
      )}
      {!editable && gone.length > 0 && <FinalRoster rows={gone} />}
      {teamList.length === 0 && status === 'scheduled' && <MakeTeams drillId={drillId} />}
      <AccountsNotice drillId={drillId} status={status} env={env} isAdmin={String(me.data?.role).toLowerCase() === 'admin'} />
    </>
  );
}

function MakeTeams({ drillId }: { drillId: number }) {
  const queryClient = useQueryClient();
  const [teamCount, setTeamCount] = useState('4');
  const [busy, setBusy] = useState(false);
  const createTeams = async () => {
    setBusy(true);
    try {
      await competitionApi.createTeams(drillId, Number(teamCount));
      toast.success('Teams created');
      await Promise.all(['teams', 'rounds'].map((key) => queryClient.invalidateQueries({ queryKey: [key, drillId] })));
    } catch (e) {
      toast.error(errorText(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card className="mt-4">
      <CardHeader>
        <CardTitle>Run it as a team competition?</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        <p className="text-muted-foreground">This makes named teams and plans two rounds: half the teams attack while the other half defend, then they switch. You can undo it until the exercise starts, and change the rounds on the Competition page.</p>
        <div className="flex gap-2">
          <Select aria-label="Number of teams" value={teamCount} onChange={(e) => setTeamCount(e.target.value)} className="w-32">
            {['2', '4', '6'].map((n) => (
              <option key={n} value={n}>
                {n} teams
              </option>
            ))}
          </Select>
          <Button variant="outline" disabled={busy} onClick={() => void createTeams()}>
            Create teams
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}
