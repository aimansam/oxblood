import { ArrowLeft } from 'lucide-react';
import { Link, useParams } from 'react-router-dom';
import { useDrills, useEnvironmentLock, useMe, useScenarioCatalog, useScenarioReadiness } from '@/api/hooks';
import { EmptyState } from '@/components/EmptyState';
import { ErrorNote } from '@/components/ErrorNote';
import { PageHeader } from '@/components/PageHeader';
import { Chip } from '@/components/StatusChip';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { cn } from '@/lib/utils';
import { machineName } from '../wizard/provision';
import { useWizard } from '../wizard/WizardProvider';
import {
  attackPath,
  difficultyLabel,
  durationLabel,
  machineSystem,
  networkName,
  objectiveText,
  organization,
  pathSetup,
  playGuide,
  runtimeSpec,
  scenarioName,
  scenarioVmLabel,
  sideObjectives,
  summary,
  summaryStats,
  vmLabel,
  vulnerabilities,
  winConditions,
} from './helpers';
import { trainsText } from '../skills/words';
import { readinessChip, readinessNote } from './install';

const capital = (text: string) => (text ? text[0].toUpperCase() + text.slice(1) : text);

function Stat({ label, value }: { label: string; value: number }) {
  return (
    <div className="rounded-md border border-border px-3 py-2">
      <div className="text-xl font-semibold tabular-nums">{value}</div>
      <div className="text-xs text-muted-foreground">{label}</div>
    </div>
  );
}

function Machine({ role, code }: { role: string; code: string }) {
  const name = machineName(role);
  return (
    <>
      <strong className="font-semibold">{name}</strong>
      {code.toLowerCase() !== name.toLowerCase() && <span className="ml-2 font-mono text-xs text-muted-foreground">{code}</span>}
    </>
  );
}

function BackLink() {
  return (
    <Link to="/organizations" className="mb-4 inline-flex items-center gap-1 text-muted-foreground hover:text-foreground">
      <ArrowLeft className="h-4 w-4" aria-hidden /> Organizations
    </Link>
  );
}

/** Another exercise holds the one range. */
function RangeInUse() {
  const lock = useEnvironmentLock();
  const drills = useDrills();
  if (!lock.data || lock.data.available) return null;
  const id = lock.data.drill_id;
  const title = drills.data?.find((d) => d.id === id)?.title ?? `exercise ${id}`;
  return (
    <p role="status" className="mb-4 rounded-md border border-warning bg-warning/10 px-3 py-2">
      The range is in use{id ? <> by <Link className="font-semibold underline" to={`/exercises?drill=${id}`}>{title}</Link></> : ''}. A new exercise can be scheduled, but its range can only be prepared once that one is finished.
    </p>
  );
}

export function OrganizationDetail() {
  const { id } = useParams();
  const wizard = useWizard();
  const isAdmin = useMe().data?.role === 'admin';
  const { data, isLoading, error, refetch } = useScenarioCatalog();
  const readiness = useScenarioReadiness();
  const scenario = data?.find((s) => String(s.id) === id);

  if (isLoading) return <Skeleton className="h-64 w-full" />;
  if (!data) {
    return (
      <>
        <BackLink />
        <ErrorNote title="This organization could not be loaded." error={error} onRetry={() => void refetch()} />
      </>
    );
  }
  if (!scenario) {
    return (
      <EmptyState
        title="This organization is not installed"
        hint={isAdmin ? 'Its scenario may have been uninstalled. You can install it again under Manage scenarios.' : 'Its scenario may have been uninstalled. An admin can install it again.'}
        action={
          <Button asChild variant="outline">
            <Link to="/organizations">Back to organizations</Link>
          </Button>
        }
      />
    );
  }

  const stats = summaryStats(scenario);
  const trains = trainsText(scenario.trains);
  const machines = (runtimeSpec(scenario).assets ?? []) as Record<string, unknown>[];
  const path = attackPath(scenario);
  const weaknesses = vulnerabilities(scenario);
  const guide = playGuide(scenario);
  const name = organization(scenario);
  const facts = [scenarioName(scenario) === name ? '' : scenarioName(scenario), difficultyLabel(scenario.difficulty), durationLabel(scenario.duration_min), `version ${scenario.version}`];
  const state = readiness.data?.find((r) => r.name === scenario.name);
  const note = state ? readinessNote(state.status, state.detail) : null;

  return (
    <>
      <BackLink />
      <PageHeader
        title={name}
        description={facts.filter(Boolean).join(' · ')}
        actions={isAdmin ? <Button onClick={() => wizard.open({ scenarioId: scenario.id })}>Create exercise</Button> : undefined}
      />
      {state && (
        <p role="status" className="mb-4 flex flex-wrap items-center gap-2">
          <Chip {...readinessChip(state.status)} />
          {note && <span className="min-w-0">{note}</span>}
        </p>
      )}
      <RangeInUse />

      <p className="mb-4 max-w-3xl text-muted-foreground">{summary(scenario)}</p>
      {trains && <p className="mb-4 max-w-3xl">{trains}</p>}
      <div className="mb-6 grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Stat label="Machines" value={stats.machines} />
        <Stat label="Networks" value={stats.networks} />
        <Stat label="Objectives" value={stats.objectives} />
        <Stat label="Flags" value={stats.flags} />
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>Attack path</CardTitle>
          </CardHeader>
          <CardContent>
            {path.length === 0 ? (
              <p className="py-2 text-muted-foreground">This scenario does not describe an attack path.</p>
            ) : (
              <>
                <p className="text-xs text-muted-foreground">The route Red is meant to take. Players do not see this page.</p>
                <ol className="divide-y divide-border">
                  {path.map((step, i) => {
                    const setup = pathSetup(scenario, step.asset);
                    const weakness = weaknesses.find((w) => w.asset === step.asset);
                    return (
                      <li key={i} className="flex gap-3 py-3">
                        <span aria-hidden className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-muted text-xs font-semibold tabular-nums">{i + 1}</span>
                        <div className="min-w-0 space-y-0.5">
                          <div><Machine role={step.asset} code={scenarioVmLabel(scenario, step.asset)} /></div>
                          {step.goal && <p>{capital(step.goal)}</p>}
                          <p className="text-xs text-muted-foreground">
                            {[setup.networks, setup.reach && `reached from ${setup.reach}`].filter(Boolean).join(', ')}
                          </p>
                          {weakness?.issue && <p className="text-xs"><b className="font-semibold">Weakness:</b> {weakness.issue}</p>}
                        </div>
                      </li>
                    );
                  })}
                </ol>
              </>
            )}
          </CardContent>
        </Card>

        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>Weaknesses</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            <p className="text-xs text-muted-foreground">Built in on purpose, as described by the scenario. OxBlood does not test them.</p>
            <div className="grid gap-3 sm:grid-cols-2">
              {weaknesses.length === 0 && <p className="text-muted-foreground">This scenario lists no weaknesses.</p>}
              {weaknesses.map((w, i) => {
                const cves: string[] = Array.isArray(w.cve_ids) ? w.cve_ids : [];
                return (
                  <article key={i} className="min-w-0 rounded-md border border-border p-3">
                    <div className="text-xs"><Machine role={w.asset} code={scenarioVmLabel(scenario, w.asset)} /></div>
                    <h3 className="mt-1 font-medium">{w.issue || 'Weakness'}</h3>
                    {w.detail && <p className="mt-1 break-words text-xs text-muted-foreground">{w.detail}</p>}
                    {cves.length > 0 && (
                      <div className="mt-2 flex flex-wrap gap-1.5">
                        {cves.map((c) => <span key={c} className="rounded bg-muted px-1.5 py-0.5 font-mono text-xs">{c}</span>)}
                      </div>
                    )}
                  </article>
                );
              })}
            </div>
          </CardContent>
        </Card>

        {(['red', 'blue'] as const).map((side) => (
          <Card key={side}>
            <CardHeader>
              <CardTitle className={cn(side === 'red' ? 'text-danger' : 'text-info')}>{side === 'red' ? 'Red attacks' : 'Blue defends'}</CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              <Section title="Objectives">
                <List items={sideObjectives(scenario, side).map(objectiveText)} empty="No objectives." />
              </Section>
              <Section title={winConditions(scenario, side).length > 1 ? 'Wins when any of these is true' : 'Wins when'}>
                <List items={winConditions(scenario, side)} empty="Not described." />
              </Section>
              <Section title="Guide" note={`${side === 'red' ? 'Red' : 'Blue'} players can read this on their mission page.`}>
                <List ordered items={guide[side]} empty="No guide." />
              </Section>
            </CardContent>
          </Card>
        ))}

        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>Machines</CardTitle>
          </CardHeader>
          <CardContent>
            <ul className="divide-y divide-border">
              {machines.map((a, i) => (
                <li key={i} className="grid gap-x-4 gap-y-0.5 py-2 sm:grid-cols-3">
                  <span><Machine role={String(a.role ?? '')} code={vmLabel(a)} /></span>
                  <span className="text-muted-foreground">{machineSystem(a)}</span>
                  <span className="text-muted-foreground">{((a.networks ?? []) as string[]).map(networkName).join(', ')}</span>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      </div>
    </>
  );
}

function Section({ title, note, children }: { title: string; note?: string; children: React.ReactNode }) {
  return (
    <section>
      <h3 className="mb-1 text-xs font-semibold text-muted-foreground">{title}</h3>
      {children}
      {note && <p className="mt-1 text-xs text-muted-foreground">{note}</p>}
    </section>
  );
}

function List({ items, empty, ordered }: { items: string[]; empty: string; ordered?: boolean }) {
  if (items.length === 0) return <p className="text-muted-foreground">{empty}</p>;
  const Tag = ordered ? 'ol' : 'ul';
  return (
    <Tag className={cn('space-y-1 pl-5', ordered ? 'list-decimal' : 'list-disc')}>
      {items.map((item, i) => <li key={i} className="break-words">{item}</li>)}
    </Tag>
  );
}
