import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { toast } from 'sonner';
import { drillsApi } from '@/api/drills';
import { useDrills, useMe, useRangeStatus } from '@/api/hooks';
import type { Drill } from '@/api/types';
import { ErrorNote } from '@/components/ErrorNote';
import { PageHeader } from '@/components/PageHeader';
import { Chip } from '@/components/StatusChip';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import { Skeleton } from '@/components/ui/skeleton';
import { cn } from '@/lib/utils';
import { viewOf } from '../exercises/filter';
import { type RangeCheck, startBlockers, useStartChecks } from '../exercises/startChecks';
import { exerciseState, exerciseWhen } from '../exercises/state';
import { useRefusal } from '../exercises/useRefusal';
import { useWizard } from '../wizard/WizardProvider';
import { type Checks, currentDrill, isBuilt, nextStep } from './next';

function Row({ label, value, ok, detail }: { label: string; value: string; ok: boolean; detail?: string | null }) {
  return (
    <li className="py-2">
      <div className="flex items-center justify-between gap-4">
        <span className="flex min-w-0 items-center gap-2">
          <span aria-hidden className={cn('led shrink-0', ok ? 'led-ok' : 'led-warn')} />
          <span className="min-w-0 break-words">{label}</span>
        </span>
        <span className="shrink-0 text-muted-foreground">{value}</span>
      </div>
      {detail && <p className="break-words pl-4 text-xs text-muted-foreground">{detail}</p>}
    </li>
  );
}

/** The checks Start depends on: what is still wrong by name, and how many passed. */
function RangeChecks({ drill, checks }: { drill: Drill | undefined; checks: Checks }) {
  const nothing = !drill || viewOf(drill) === 'archive' || drill.scenario_id == null;
  if (nothing) return <p className="text-muted-foreground">Nothing to check: no exercise has a range now.</p>;
  if (!isBuilt(drill)) return <p className="text-muted-foreground">{exerciseState(drill).range}. The checks run once the range is built.</p>;
  if (checks === 'loading') return <Skeleton className="h-16 w-full" />;
  if (checks === 'failed') return <p className="text-muted-foreground">The checks could not be read. Trying again.</p>;
  const required = checks.filter((c) => c.required);
  const unmet: RangeCheck[] = startBlockers(checks);
  const passed = required.length - unmet.length;
  return (
    <ul className="divide-y divide-border">
      {unmet.map((c) => (
        <Row key={c.id ?? c.label} label={c.label} value={c.state === 'starting' ? 'Waiting' : 'Needs attention'} ok={false} detail={c.detail} />
      ))}
      <Row label={unmet.length ? 'Checks passed' : 'All checks passed'} value={`${passed} of ${required.length}`} ok={required.length > 0 && unmet.length === 0} />
    </ul>
  );
}

const PROXMOX = { connected: 'Connected', not_set_up: 'Not set up', unreachable: 'Not answering' } as const;

function RangeStatus() {
  const { data, isError } = useRangeStatus();
  if (!data) return isError ? <p className="text-muted-foreground">Could not check Proxmox. Trying again.</p> : <Skeleton className="h-16 w-full" />;
  const connected = data.proxmox === 'connected';
  return (
    <ul className="divide-y divide-border">
      <Row label="Proxmox" value={PROXMOX[data.proxmox]} ok={connected} detail={connected ? null : 'No range can be built until it is connected.'} />
      {connected && <Row label="Range machines" value={data.machines_total ? `${data.machines_running} of ${data.machines_total} running` : 'None yet'} ok />}
    </ul>
  );
}

/** One question: what should the operator do now? Counts and activity live on the Overview. */
export function MissionControlPage() {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const wizard = useWizard();
  const me = useMe();
  const isAdmin = me.data?.role === 'admin';
  const drills = useDrills();
  const [busy, setBusy] = useState(false);
  const [confirming, setConfirming] = useState(false);

  const drill = drills.data ? currentDrill(drills.data) : undefined;
  const refused = useRefusal(drill?.id);
  const range = useStartChecks(drill?.id ?? null, drill !== undefined && viewOf(drill) === 'operations' && drill.scenario_id != null);
  const checks: Checks = range.data?.checks ?? (range.isError ? 'failed' : 'loading');
  const next = me.data && drills.data ? nextStep(drill, checks, isAdmin) : null;
  const state = drill && exerciseState(drill);

  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    try {
      await fn();
    } catch (err) {
      refused(err);
    } finally {
      await Promise.all([['drills'], ['range-health'], ['range-status']].map((queryKey) => qc.invalidateQueries({ queryKey })));
      setBusy(false);
      setConfirming(false);
    }
  };

  const prepare = (id: number) =>
    act(async () => {
      await drillsApi.prepare(id);
      toast.success('Range preparation started');
    });

  const start = (id: number) =>
    act(async () => {
      await drillsApi.start(id);
      toast.success('Exercise started');
      navigate(`/live/${id}`);
    });

  const button = () => {
    if (!next || next.kind === 'wait') return null;
    if (next.kind === 'link' && next.to) {
      return (
        <Button asChild>
          <Link to={next.to}>{next.label}</Link>
        </Button>
      );
    }
    const onClick = next.kind === 'create' ? () => wizard.open() : next.kind === 'start' ? () => setConfirming(true) : () => drill && prepare(drill.id);
    return (
      <Button disabled={busy} onClick={onClick}>
        {next.label}
      </Button>
    );
  };

  return (
    <>
      <PageHeader
        title="Mission Control"
        description="What to do next, and whether the range is ready for it."
        actions={isAdmin && drill ? <Button variant="outline" onClick={() => wizard.open()}>New exercise</Button> : undefined}
      />
      {drills.isError && !drills.data ? (
        <ErrorNote error={drills.error} onRetry={() => drills.refetch()} />
      ) : (
        <>
          <Card className="mb-4" aria-label="Next step">
            <CardContent className="flex flex-wrap items-center justify-between gap-4">
              {!drills.data ? (
                <Skeleton className="h-14 w-full" />
              ) : (
                <>
                  <div className="min-w-0 flex-1 basis-72 space-y-1">
                    {drill && state ? (
                      <>
                        <h2 className="break-words text-xl font-semibold">{drill.title}</h2>
                        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-muted-foreground">
                          <Chip label={state.label} tone={state.tone} />
                          <span>{exerciseWhen(drill)}</span>
                        </div>
                      </>
                    ) : (
                      <h2 className="text-xl font-semibold">No exercise yet</h2>
                    )}
                    {next ? <p className="break-words pt-1">{next.detail}</p> : <Skeleton className="h-5 w-64 max-w-full" />}
                  </div>
                  {button()}
                </>
              )}
            </CardContent>
          </Card>
          <div className="grid gap-4 lg:grid-cols-2 [&>*]:min-w-0">
            <Card>
              <CardHeader>
                <CardTitle>Range checks</CardTitle>
              </CardHeader>
              <CardContent>{drills.data ? <RangeChecks drill={drill} checks={checks} /> : <Skeleton className="h-16 w-full" />}</CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>Proxmox</CardTitle>
              </CardHeader>
              <CardContent>
                <RangeStatus />
              </CardContent>
            </Card>
          </div>
        </>
      )}
      <ConfirmDialog
        open={confirming && drill !== undefined}
        title="Start this exercise?"
        description={`Players get into the range and the clock starts: ${drill?.duration_limit_minutes ? `${drill.duration_limit_minutes} minutes` : 'no time limit'}.`}
        confirmLabel="Start exercise"
        cancelLabel="Not yet"
        busy={busy}
        onCancel={() => setConfirming(false)}
        onConfirm={() => drill && start(drill.id)}
      />
    </>
  );
}
