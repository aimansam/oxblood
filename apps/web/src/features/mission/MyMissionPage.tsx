import { Link } from 'react-router-dom';
import { useMe } from '@/api/hooks';
import { EmptyState } from '@/components/EmptyState';
import { ErrorNote } from '@/components/ErrorNote';
import { Chip } from '@/components/StatusChip';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { formatSeconds, useNow } from '@/lib/useNow';
import { formatWhen } from '@/lib/utils';
import { readClock } from '../threat-map/clock';
import { STATES } from '../skills/words';
import { Fixes } from './Fixes';
import { IncidentReport } from './IncidentReport';
import { Questions } from './Questions';
import { TeamCard } from './TeamCard';
import { Timeline } from './Timeline';
import { VpnBox } from './VpnBox';
import { type Mission, useMyMissions } from './api';
import { describeMission, sideName } from './describe';

/** The single screen a red/blue player lands on: what they play, on which side, and what to do now. */
export function MyMissionPage() {
  const { data: me } = useMe();
  const missions = useMyMissions();

  if (!missions.data) {
    return (
      <Page>
        {missions.isError ? <ErrorNote title="Your mission could not be loaded." error={missions.error} onRetry={() => void missions.refetch()} /> : <Skeleton className="h-48 w-full" />}
      </Page>
    );
  }
  const { open, ended } = missions.data;
  // The result of the last exercise stays until there is a next one.
  const mission = open[0] ?? ended[0];
  const others = open.slice(1);
  const earlier = open.length ? ended : ended.slice(1);

  return (
    <Page>
      {missions.isError && <ErrorNote title="This page could not be updated, so it may be out of date." error={missions.error} onRetry={() => void missions.refetch()} />}
      {mission ? <MissionView key={mission.id} mission={mission} receivedAt={missions.dataUpdatedAt} me={me?.sub} /> : <NoMission />}
      <MissionList title="Your other exercises" missions={others} />
      <MissionList title="Earlier exercises" missions={earlier} />
    </Page>
  );
}

const Page = ({ children }: { children: React.ReactNode }) => <div className="mx-auto max-w-3xl space-y-4 px-4 py-6 sm:px-6 sm:py-10">{children}</div>;

const NoMission = () => (
  <>
    <h1 className="text-2xl font-extrabold tracking-tight">My mission</h1>
    <EmptyState title="No mission yet" hint="An operator adds you to an exercise. It appears here by itself." />
  </>
);

function MissionView({ mission: m, receivedAt, me }: { mission: Mission; receivedAt: number; me?: string }) {
  const { label, tone, detail } = describeMission(m);
  const playing = m.state === 'live' || m.state === 'paused';
  return (
    <>
      <section aria-label="Mission" className="space-y-4 rounded-lg border border-border bg-card p-4 sm:p-6">
        <div>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
            <h1 className="min-w-0 break-words text-2xl font-extrabold tracking-tight">{m.title}</h1>
            <Chip label={label} tone={tone} />
          </div>
          {m.scenario && <p className="text-muted-foreground">{m.scenario}</p>}
        </div>
        {/* Only this line is read out when it changes, not the clock and the scores. */}
        <p role="status">{detail}</p>
        <dl className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          {m.side && (
            <Fact label="Your side">
              <span className={m.side === 'red' ? 'text-danger' : 'text-info'}>{sideName(m.side)}</span>
            </Fact>
          )}
          {playing ? <PlayTime mission={m} receivedAt={receivedAt} /> : m.state !== 'ended' && m.duration_limit_minutes != null && <Fact label="Length">{m.duration_limit_minutes} min</Fact>}
          {m.points != null && <Fact label="Your points">{m.points}</Fact>}
          {m.objectives_total ? <Fact label="Objectives done">{`${m.objectives_done} of ${m.objectives_total}`}</Fact> : null}
        </dl>
        {playing && (
          <Button asChild className="w-full sm:w-auto">
            <Link to={`/live/${m.id}`}>Open the map</Link>
          </Button>
        )}
      </section>
      <VpnBox mission={m} />
      <SignIns mission={m} />
      <Questions mission={m} />
      <Fixes mission={m} />
      <IncidentReport mission={m} />
      <Timeline mission={m} />
      <Work mission={m} />
      {m.team_play && <TeamCard mission={m} me={me} />}
      {m.guide.length > 0 && (
        <section className="rounded-lg border border-border bg-card p-4">
          <h2 className="mb-2 font-semibold">{m.side === 'blue' ? 'Defense guide' : 'Attack guide'}</h2>
          <ol className="list-decimal space-y-1 break-words pl-5 text-muted-foreground">
            {m.guide.map((step, i) => (
              <li key={i}>{step}</li>
            ))}
          </ol>
        </section>
      )}
    </>
  );
}

const ACCOUNT_USE = { investigation: 'To read the logs', repair: 'To make the fixes' } as const;

/** What Blue signs in to the machines with. The repair account appears once fixing is open. */
function SignIns({ mission: { accounts } }: { mission: Mission }) {
  if (accounts.length === 0) return null;
  return (
    <section aria-label="Your sign-ins" className="space-y-2 rounded-lg border border-border bg-card p-4">
      <h2 className="font-semibold">Your sign-ins to the machines</h2>
      <dl className="space-y-1">
        {accounts.map((a) => (
          <div key={a.use} className="flex flex-wrap items-center justify-between gap-x-3">
            <dt className="text-muted-foreground">{ACCOUNT_USE[a.use]}</dt>
            <dd className="select-all break-all font-mono">
              {a.user} / {a.password}
            </dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

/** The player's positions in the team, and the skills they have practised so far. Never what is still to come. */
function Work({ mission: { positions, skills, state } }: { mission: Mission }) {
  if (positions.length === 0 && skills.length === 0) return null;
  return (
    <section aria-label="Your work" className="space-y-3 rounded-lg border border-border bg-card p-4">
      {positions.length > 0 && (
        <div>
          <h2 className="font-semibold">{state === 'ended' ? 'Your positions were' : positions.length === 1 ? 'Your position' : 'Your positions'}</h2>
          <ul>
            {positions.map((p) => (
              <li key={p.name}>
                {sideName(p.side)}: <b className="font-semibold">{p.name}</b>. <span className="text-muted-foreground">{p.about}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {skills.length > 0 && (
        <div>
          <h2 className="font-semibold">You practised</h2>
          <ul className="space-y-1">
            {skills.map((s) => (
              <li key={s.label} className="flex flex-wrap items-center justify-between gap-x-3">
                {s.label} <Chip label={STATES[s.state].mine} tone={STATES[s.state].tone} />
              </li>
            ))}
          </ul>
          <Link className="mt-2 inline-block font-semibold underline" to="/skills">
            See all my skills
          </Link>
        </div>
      )}
    </section>
  );
}

function PlayTime({ mission, receivedAt }: { mission: Mission; receivedAt: number }) {
  const clock = readClock(mission.clock, receivedAt, useNow());
  if (!clock) return null;
  return clock.left != null ? <Fact label="Time left">{formatSeconds(clock.left)}</Fact> : <Fact label="Played">{formatSeconds(clock.played)}</Fact>;
}

const Fact = ({ label, children }: { label: string; children: React.ReactNode }) => (
  <div className="flex flex-col-reverse justify-end rounded-xl bg-muted px-3 py-2">
    <dt className="text-xs text-muted-foreground">{label}</dt>
    <dd className="text-lg font-extrabold tabular-nums">{children}</dd>
  </div>
);

function MissionList({ title, missions }: { title: string; missions: Mission[] }) {
  if (missions.length === 0) return null;
  return (
    <section aria-label={title}>
      <h2 className="mb-2 font-semibold">{title}</h2>
      <ul className="divide-y divide-border rounded-lg border border-border bg-card">
        {missions.map((m) => {
          const { label, tone } = describeMission(m);
          const when = m.state === 'ended' ? formatWhen(m.ended_at) : m.scheduled_start_at ? `Planned for ${formatWhen(m.scheduled_start_at)}` : null;
          return (
            <li key={m.id} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 px-4 py-2">
              <span className="min-w-0 break-words font-medium">{m.title}</span>
              <span className="flex flex-wrap items-center gap-3 text-sm text-muted-foreground">
                {when}
                {m.points != null && <span className="tabular-nums">{m.points} points</span>}
                {m.state === 'live' || m.state === 'paused' ? (
                  <Link className="font-semibold text-foreground underline" to={`/live/${m.id}`}>
                    Open the map
                  </Link>
                ) : null}
                {m.state !== 'ended' && <Chip label={label} tone={tone} />}
              </span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
