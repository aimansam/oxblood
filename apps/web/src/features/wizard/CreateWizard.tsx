import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Check, ChevronLeft, ChevronRight, Loader2 } from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { toast } from 'sonner';
import { useScenarioCatalog } from '@/api/hooks';
import { drillsApi } from '@/api/drills';
import { http } from '@/api/http';
import type { DrillStatus, Scenario } from '@/api/types';
import { Button } from '@/components/ui/button';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import { Dialog, DialogBody, DialogContent, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Field, Select, Textarea } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import { cn } from '@/lib/utils';
import { ScenarioCard } from '../scenarios/ScenarioCard';
import { defaultDrillTitle, initials, organization, scenarioName, summary } from '../scenarios/helpers';
import { DEFAULT_FORMAT, type Format, copiesOf, hasBlueWork, memoryEstimate, useScenarioPreflight } from './format';
import { MAX_PARTICIPANTS, validateDetails } from './readiness';
import { ROSTER_CHECK, startBlockers, useStartChecks } from '../exercises/startChecks';
import { useNewPasswordsOf } from '../players/newPasswords';
import { ProvisionPlayers } from './ProvisionPlayers';
import { ProvisionStep } from './ProvisionStep';
import { provisionPhase } from './provision';
import { useReadiness } from './useReadiness';

const STEPS = ['Catalog', 'Details', 'Format', 'Setup', 'Snapshots', 'Provision'] as const;
const LAST_FORM_STEP = 5; // Snapshots; the Provision step (6) is a progress screen

interface Props {
  open: boolean;
  initialScenarioId: number | null;
  onOpenChange: (open: boolean) => void;
}

export function CreateWizard({ open, initialScenarioId, onOpenChange }: Props) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const catalog = useScenarioCatalog();
  const scenarios = useMemo(() => catalog.data ?? [], [catalog.data]);

  const [step, setStep] = useState(initialScenarioId ? 2 : 1);
  const [scenarioId, setScenarioId] = useState<number | null>(initialScenarioId);
  const [rest, setRest] = useState({ description: '', duration: '60', maxParticipants: '10' });
  const [format, setFormat] = useState<Format>(DEFAULT_FORMAT);
  const [formatApplied, setFormatApplied] = useState(false);
  // null until the user types a title; then the scenario's default title is shown instead.
  const [titleOverride, setTitleOverride] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [createdId, setCreatedId] = useState<number | null>(null);
  const unsavedPasswords = useNewPasswordsOf(createdId ?? 0).unsaved;
  const [startedAt, setStartedAt] = useState<number | null>(null);
  const [confirming, setConfirming] = useState<null | 'schedule' | 'prepare'>(null);
  // Why the server would not start the build; without this the page would wait for a build that never began.
  const [refused, setRefused] = useState<string | null>(null);
  const [now, setNow] = useState(() => Date.now());
  // Where the operator was going when unsaved passwords held them back.
  const [leaving, setLeaving] = useState<null | (() => void)>(null);

  const scenario: Scenario | undefined = scenarios.find((s) => s.id === scenarioId);
  const fields = { ...rest, type: format.mode === 'team' ? 'team' : 'individual', title: titleOverride ?? (scenario ? defaultDrillTitle(scenario) : '') };
  const preflight = useScenarioPreflight(scenarioId, open && step >= 3);
  const errors = validateDetails(fields);
  const readiness = useReadiness(scenario, open && step === 4);

  // Provisioning progress: poll until the backend reports a terminal state.
  const status = useQuery<DrillStatus>({
    queryKey: ['drill-status', createdId],
    enabled: open && step === 6 && createdId !== null && startedAt !== null,
    queryFn: () => drillsApi.status(createdId as number),
    refetchInterval: (q) => (provisionPhase(q.state.data).terminal ? false : 3000),
  });
  const phase = provisionPhase(status.data, startedAt, now, refused);
  const building = open && step === 6 && !phase.terminal;
  useEffect(() => {
    if (phase.terminal) void queryClient.invalidateQueries({ queryKey: ['drills'] });
  }, [phase.terminal, queryClient]);
  // The build clock; it stops with the build, so the time it took stays on screen.
  useEffect(() => {
    if (!building) return;
    const id = setInterval(() => setNow(Date.now()), 5000);
    return () => clearInterval(id);
  }, [building]);

  const built = phase.ready || phase.validationFailed;
  const checks = useStartChecks(createdId, open && step === 6 && built);
  const blockers = startBlockers(checks.data?.checks);
  const rangeBlockers = blockers.filter((c) => c.id !== ROSTER_CHECK);
  const cannotStart = !built
    ? 'You can start when the range is ready.'
    : checks.isLoading
      ? 'Checking the range…'
      : rangeBlockers.length > 0
        ? 'You can start when the failed checks pass.'
        : (blockers[0]?.detail ?? blockers[0]?.label ?? null);

  // Every way out of the window goes through here: new passwords cannot be shown again.
  const leave = (go: () => void) => (unsavedPasswords > 0 ? setLeaving(() => go) : go());
  const goTo = (path: string) =>
    leave(() => {
      onOpenChange(false);
      navigate(path);
    });

  const setField = (key: 'title' | 'description' | 'duration' | 'maxParticipants', value: string) => (key === 'title' ? setTitleOverride(value) : setRest((f) => ({ ...f, [key]: value })));

  const next = () => {
    if (step === 1 && !scenarioId) return toast.error('Choose a scenario first');
    if (step === 2 && Object.keys(errors).length) return toast.error(Object.values(errors)[0]);
    if (step === 3 && format.layout === 'separate' && preflight.data?.copies_supported === false) return toast.error('This scenario cannot run one range per match. Choose a shared range.');
    setStep((s) => Math.min(LAST_FORM_STEP, s + 1));
  };

  const createDrill = async (): Promise<number | null> => {
    if (!scenarioId) {
      setStep(1);
      toast.error('Choose a scenario first');
      return null;
    }
    if (Object.keys(errors).length) {
      setStep(2);
      toast.error(Object.values(errors)[0]);
      return null;
    }
    if (createdId) return createdId;
    const created = await drillsApi.create({
      title: fields.title.trim(),
      description: fields.description.trim() || null,
      drill_type: fields.type,
      duration_limit_minutes: fields.duration ? Number(fields.duration) : null,
      max_participants: fields.maxParticipants ? Number(fields.maxParticipants) : null,
      scenario_id: scenarioId,
    });
    setCreatedId(created.drill_id);
    void queryClient.invalidateQueries({ queryKey: ['drills'] });
    return created.drill_id;
  };

  // Teams, rounds, the range layout and what happens to the accounts, in one idempotent call that has
  // to land before the range is prepared: the layout cannot change once a range exists.
  const applyFormat = async (id: number) => {
    if (formatApplied) return;
    await http.put(`/api/v2/drills/${id}/format`, {
      mode: format.mode,
      teams: format.teams,
      rounds: format.rounds,
      layout: format.layout,
      keep_accounts: !format.destroyAccounts,
      blue_report: hasBlueWork(scenario) ? format.blueReport : null,
    });
    setFormatApplied(true);
  };

  const prepare = async (id: number) => {
    setRefused(null);
    setStartedAt(Date.now());
    setNow(Date.now());
    try {
      await drillsApi.prepare(id);
    } catch (err) {
      setRefused(err instanceof Error ? err.message.replace(/^API error: \d+ /, '') : 'Request failed');
    }
  };

  const run = async (mode: 'schedule' | 'prepare') => {
    setConfirming(null);
    setBusy(true);
    try {
      const id = await createDrill();
      if (!id) return;
      await applyFormat(id);
      if (mode === 'schedule') {
        toast.success('Exercise created and scheduled');
        onOpenChange(false);
        navigate(`/exercises?drill=${id}`);
        return;
      }
      setStep(6);
      await prepare(id);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Request failed');
    } finally {
      setBusy(false);
    }
  };

  // Not-ready ranges can still be scheduled, but the operator has to confirm it.
  const request = (mode: 'schedule' | 'prepare') => {
    if (readiness.data && !readiness.data.startable) setConfirming(mode);
    else void run(mode);
  };

  const retry = async () => {
    if (!createdId) return;
    setBusy(true);
    await prepare(createdId);
    await status.refetch();
    setBusy(false);
  };

  const start = async () => {
    if (!createdId) return;
    setBusy(true);
    try {
      await drillsApi.start(createdId);
      toast.success('Exercise started');
      void queryClient.invalidateQueries({ queryKey: ['drills'] });
      onOpenChange(false);
      navigate(`/live/${createdId}`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Request failed');
      void checks.refetch();
    } finally {
      setBusy(false);
    }
  };

  const bridges = async (dryRun: boolean) => {
    setBusy(true);
    try {
      const node = readiness.data?.node ?? 'pve';
      await http.post('/api/v1/admin/pve-setup-bridges', { node, dry_run: dryRun });
      toast.success(dryRun ? 'Dry run finished' : 'Bridges applied');
      await readiness.refetch();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Bridge setup failed');
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <Dialog open={open} onOpenChange={(o) => (o ? onOpenChange(true) : leave(() => onOpenChange(false)))}>
        <DialogContent wide aria-describedby={undefined}>
          <DialogHeader>
            <DialogTitle>New exercise</DialogTitle>
            <ol className="mt-3 flex gap-1" aria-label="Steps">
              {STEPS.map((label, i) => {
                const n = i + 1;
                const state = n === step ? 'current' : n < step ? 'done' : 'todo';
                return (
                  <li key={label} className="sm:flex-1">
                    <button
                      disabled={busy || step === 6 || n > Math.max(step, 1) || (n >= 3 && !scenarioId)}
                      onClick={() => setStep(n)}
                      aria-current={state === 'current' ? 'step' : undefined}
                      className={cn(
                        'flex w-full items-center justify-center gap-1.5 rounded-md border px-2 py-1.5 text-xs',
                        state === 'current' ? 'border-primary text-foreground' : 'border-border text-muted-foreground',
                      )}
                    >
                      {state === 'done' ? <Check className="h-3 w-3" /> : <span>{n}</span>}
                      {/* A phone has room for one name: the step you are on. */}
                      <span className={state === 'current' ? undefined : 'sr-only sm:not-sr-only'}>{label}</span>
                    </button>
                  </li>
                );
              })}
            </ol>
          </DialogHeader>

          <DialogBody className="min-h-[18rem]">
            {step === 1 && <CatalogStep scenarios={scenarios} loading={catalog.isLoading} selected={scenarioId} onSelect={setScenarioId} />}
            {step === 2 && (
              <DetailsStep
                scenario={scenario}
                fields={fields}
                errors={errors}
                onChange={setField}
              />
            )}
            {step === 3 && (
              <FormatStep
                format={format}
                onChange={(patch) => setFormat((f) => ({ ...f, ...patch }))}
                maxParticipants={Number(rest.maxParticipants) || 0}
                preflight={preflight.data}
                loading={preflight.isLoading}
                blueWork={hasBlueWork(scenario)}
              />
            )}
            {step === 4 && <SetupStep scenario={scenario} readiness={readiness} busy={busy} onBridges={bridges} />}
            {step === 5 && <SnapshotsStep scenarioId={scenarioId} scenario={scenario} />}
            {step === 6 && (
              <>
                <ProvisionStep phase={phase} assets={status.data?.provision?.assets ?? []} elapsedMs={startedAt === null || refused ? null : now - startedAt} checking={!checks.data} failedChecks={rangeBlockers} />
                {createdId && (!phase.stopped || unsavedPasswords > 0) && (
                  <ProvisionPlayers
                    drillId={createdId}
                    title={fields.title.trim()}
                    maxParticipants={Number(rest.maxParticipants) || 10}
                    destroyAccounts={format.destroyAccounts}
                    building={building}
                  />
                )}
              </>
            )}
          </DialogBody>

          <DialogFooter className={cn('justify-between', step === 6 && 'flex-wrap')}>
            <div className="min-w-0">
              {step === 6 && !phase.failed && !phase.stopped && cannotStart && <p className="text-xs text-muted-foreground">{cannotStart}</p>}
              {step > 1 && step < 6 && (
                <Button variant="outline" disabled={busy} onClick={() => setStep((s) => s - 1)}>
                  <ChevronLeft className="h-4 w-4" /> Back
                </Button>
              )}
            </div>
            <div className="ml-auto flex flex-wrap items-center justify-end gap-2">
              {step < 4 && (
                <Button onClick={next} disabled={busy || (step === 1 && !scenarioId)}>
                  Next <ChevronRight className="h-4 w-4" />
                </Button>
              )}
              {step === 4 && (
                <>
                  <Button variant="outline" disabled={busy || readiness.isFetching || !scenarioId} onClick={() => request('schedule')}>
                    Create scheduled
                  </Button>
                  <Button disabled={busy || !scenarioId} onClick={next}>
                    Next <ChevronRight className="h-4 w-4" />
                  </Button>
                </>
              )}
              {step === 5 && (
                <>
                  <Button variant="outline" disabled={busy || readiness.isFetching || !scenarioId} onClick={() => request('schedule')}>
                    Create scheduled
                  </Button>
                  <Button disabled={busy || readiness.isFetching || !scenarioId} onClick={() => request('prepare')}>
                    {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : null} Prepare range
                  </Button>
                </>
              )}
              {step === 6 && (
                <>
                  <Button variant={phase.stopped ? 'primary' : 'outline'} disabled={!createdId} onClick={() => goTo(`/exercises?drill=${createdId}`)}>
                    Exercise details
                  </Button>
                  {built && (
                    <Button variant="outline" onClick={() => goTo(`/live/${createdId}`)}>
                      Open live range
                    </Button>
                  )}
                  {phase.failed && (
                    <Button disabled={busy} onClick={retry}>
                      {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : null} Retry
                    </Button>
                  )}
                  {!phase.failed && !phase.stopped && (
                    <Button disabled={busy || cannotStart !== null} onClick={() => leave(() => void start())}>
                      {busy && built ? <Loader2 className="h-4 w-4 animate-spin" /> : null} Start exercise
                    </Button>
                  )}
                </>
              )}
            </div>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <ConfirmDialog
        open={confirming !== null}
        title="Scenario not start-ready"
        description={confirming === 'prepare' ? 'The range checks have not passed. Prepare it anyway?' : 'Create it as scheduled anyway?'}
        confirmLabel={confirming === 'prepare' ? 'Prepare anyway' : 'Create'}
        onConfirm={() => confirming && void run(confirming)}
        onCancel={() => setConfirming(null)}
      />
      <ConfirmDialog
        open={leaving !== null}
        title="Leave without saving the passwords?"
        description={`You have not copied or downloaded the passwords of ${unsavedPasswords === 1 ? 'the new account' : `the ${unsavedPasswords} new accounts`}. You can still find them on the Players page, under this exercise, until you reload the page or sign out.`}
        confirmLabel="Leave anyway"
        destructive
        onConfirm={() => {
          leaving?.();
          setLeaving(null);
        }}
        onCancel={() => setLeaving(null)}
      />
    </>
  );
}

function CatalogStep({ scenarios, loading, selected, onSelect }: { scenarios: Scenario[]; loading: boolean; selected: number | null; onSelect: (id: number) => void }) {
  if (loading) return <p className="text-muted-foreground">Loading organizations…</p>;
  if (!scenarios.length) return <p className="text-muted-foreground">No organizations are installed yet. Add one under Organizations, Manage scenarios.</p>;
  return (
    <div className="flex flex-col gap-3" role="listbox" aria-label="Organizations">
      {scenarios.map((s) => (
        <ScenarioCard key={s.id} scenario={s} selected={selected === s.id} onSelect={() => onSelect(s.id)} />
      ))}
    </div>
  );
}

function DetailsStep({
  scenario,
  fields,
  errors,
  onChange,
}: {
  scenario: Scenario | undefined;
  fields: { title: string; description: string; type: string; duration: string; maxParticipants: string };
  errors: Record<string, string>;
  onChange: (key: 'title' | 'description' | 'duration' | 'maxParticipants', value: string) => void;
}) {
  return (
    <div className="space-y-4">
      {scenario && (
        <div className="flex items-start gap-3 rounded-xl border border-primary bg-primary/[0.04] p-3.5 ring-1 ring-primary/20">
          <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-primary text-xs font-extrabold text-primary-foreground ring-1 ring-inset ring-primary">{initials(scenario)}</span>
          <div className="min-w-0 flex-1">
            <div className="truncate text-sm font-semibold">{organization(scenario)}</div>
            <div className="line-clamp-2 text-xs leading-5 text-muted-foreground">{summary(scenario)}</div>
          </div>
        </div>
      )}
      <div className="grid gap-4 sm:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)_minmax(0,1fr)]">
        <Field label="Title" error={errors.title}>
          <Input value={fields.title} onChange={(e) => onChange('title', e.target.value)} />
        </Field>
        <Field label="Duration (minutes)" error={errors.duration}>
          <Input type="number" min={1} value={fields.duration} onChange={(e) => onChange('duration', e.target.value)} />
        </Field>
        <Field label="Max participants" error={errors.maxParticipants} hint={`1 to ${MAX_PARTICIPANTS}`}>
          <Input type="number" min={1} max={MAX_PARTICIPANTS} value={fields.maxParticipants} onChange={(e) => onChange('maxParticipants', e.target.value)} />
        </Field>
        <Field label="Description" className="sm:col-span-3">
          <Textarea value={fields.description} onChange={(e) => onChange('description', e.target.value)} />
        </Field>
      </div>
    </div>
  );
}

function FormatStep({
  format,
  onChange,
  maxParticipants,
  preflight,
  loading,
  blueWork,
}: {
  format: Format;
  onChange: (patch: Partial<Format>) => void;
  maxParticipants: number;
  preflight: { checks?: { id?: string | null; [k: string]: unknown }[]; copies_supported?: boolean | null; copies_note?: string | null } | undefined;
  loading: boolean;
  blueWork: boolean;
}) {
  const copies = copiesOf(format);
  const memory = memoryEstimate(preflight?.checks, copies);
  const canCopy = preflight?.copies_supported !== false;
  const choice = (mode: Format['mode'], title: string, body: string) => (
    <button
      type="button"
      aria-pressed={format.mode === mode}
      onClick={() => onChange({ mode, layout: mode === 'free' ? 'shared' : format.layout })}
      className={cn('flex-1 rounded-lg border p-4 text-left transition-colors', format.mode === mode ? 'border-primary bg-muted' : 'border-border hover:bg-muted')}
    >
      <div className="font-semibold">{title}</div>
      <p className="mt-1 text-xs text-muted-foreground">{body}</p>
    </button>
  );
  return (
    <div className="space-y-5">
      <div role="group" aria-label="Play mode" className="flex flex-col gap-3 sm:flex-row">
        {choice('free', 'Free play', 'Red and Blue players on one shared range. The simplest setup.')}
        {choice('team', 'Team competition', 'Named teams, a round schedule with the sides swapped, and a scoreboard.')}
      </div>

      {format.mode === 'team' && (
        <div className="space-y-4 rounded-lg border border-border p-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Teams" hint={maxParticipants ? `About ${Math.ceil(maxParticipants / format.teams)} players each` : undefined}>
              <Select value={format.teams} onChange={(e) => { const teams = Number(e.target.value); onChange({ teams, layout: teams < 4 ? 'shared' : format.layout }); }}>
                {[2, 4, 6].map((n) => (
                  <option key={n} value={n}>
                    {n} teams
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Rounds">
              <Select value={format.rounds} onChange={(e) => onChange({ rounds: Number(e.target.value) })}>
                <option value={1}>1 round</option>
                <option value={2}>2 rounds, sides swapped</option>
              </Select>
            </Field>
          </div>
          <Field label="Range layout">
            <Select value={format.layout} onChange={(e) => onChange({ layout: e.target.value as Format['layout'] })} aria-label="Range layout">
              <option value="shared">One shared range</option>
              <option value="separate" disabled={format.teams < 4 || !canCopy}>
                One range per match{format.teams < 4 ? ' (needs 4 or 6 teams)' : !canCopy ? ' (not possible for this scenario)' : ''}
              </option>
            </Select>
          </Field>
          {!canCopy && preflight?.copies_note && (
            <p role="alert" className="text-xs text-warning">
              {preflight.copies_note}
            </p>
          )}
          <p className="text-xs text-muted-foreground">
            {format.layout === 'separate'
              ? 'Each pair of teams plays on its own copy of the range, so one team cannot see or reuse another match\'s flags.'
              : 'All teams attack and defend the same machines.'}
          </p>
        </div>
      )}

      <div aria-live="polite" className="text-sm">
        {loading ? (
          <span className="text-muted-foreground">Checking what the range needs…</span>
        ) : memory ? (
          <span className={memory.fits === false ? 'text-danger' : 'text-muted-foreground'}>
            Memory: {memory.copies > 1 ? `${memory.copies} ranges × ${memory.perCopyGiB.toFixed(1)} GiB = ` : ''}
            <b>{memory.totalGiB.toFixed(1)} GiB</b>
            {memory.availableGiB != null ? ` of ${memory.availableGiB.toFixed(1)} GiB available` : ''}
            {memory.fits === false ? '. This will not fit; choose a shared range or fewer teams.' : ''}
          </span>
        ) : (
          <span className="text-muted-foreground">The node's free memory could not be read; Prepare checks it again.</span>
        )}
      </div>

      {blueWork && (
        <label className="flex items-start gap-2 text-sm">
          <input type="checkbox" className="mt-1" checked={format.blueReport} onChange={(e) => onChange({ blueReport: e.target.checked })} />
          <span>
            <b className="font-medium">Blue writes an incident report</b> that you mark, for up to 100 points
            <span className="block text-xs text-muted-foreground">Good for a class. Switch it off for a quick competition: the questions are then worth 100 points more. You can change it until the exercise starts.</span>
          </span>
        </label>
      )}

      <label className="flex items-start gap-2 text-sm">
        <input type="checkbox" className="mt-1" checked={format.destroyAccounts} onChange={(e) => onChange({ destroyAccounts: e.target.checked })} />
        <span>
          <b className="font-medium">Delete the accounts made for this exercise</b> when its range is cleaned up
          <span className="block text-xs text-muted-foreground">This covers pasted names and test players. Their results are kept, but they lose their My skills page. To follow a class over several exercises, keep the accounts. Accounts you add from the existing list stay.</span>
        </span>
      </label>
    </div>
  );
}

function Pill({ ok, label }: { ok: boolean; label?: string }) {
  return (
    <span className={cn('rounded-full px-2 py-0.5 text-xs font-medium', ok ? 'bg-success/15 text-success' : 'bg-danger/15 text-danger')}>
      {label ?? (ok ? 'Ready' : 'Not ready')}
    </span>
  );
}

function SetupStep({
  scenario,
  readiness,
  busy,
  onBridges,
}: {
  scenario: Scenario | undefined;
  readiness: ReturnType<typeof useReadiness>;
  busy: boolean;
  onBridges: (dryRun: boolean) => void;
}) {
  const navigate = useNavigate();
  const r = readiness.data;
  if (readiness.isLoading || readiness.isFetching) {
    return (
      <p className="flex items-center gap-2 text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" /> Checking scenario readiness…
      </p>
    );
  }
  if (readiness.isError || !r) return <p role="alert" className="text-danger">Could not check readiness: {String((readiness.error as Error | null)?.message ?? 'unknown error')}</p>;
  const row = (k: string, v: React.ReactNode) => (
    <div className="flex items-center justify-between gap-3 py-1">
      <span className="text-muted-foreground">{k}</span>
      <span>{v}</span>
    </div>
  );
  return (
    <div className="space-y-3">
      <div className="rounded-lg border border-border p-4">
        <div className="mb-2 flex items-center justify-between">
          <span className="font-medium">{scenario ? scenarioName(scenario) : 'Scenario'}</span>
          <Pill ok={r.startable} />
        </div>
        {r.infraDown && (
          <div role="alert" className="my-2 flex items-center justify-between gap-3 rounded-md border border-danger/40 bg-danger/10 px-3 py-2 text-danger">
            <span>
              <strong>Proxmox is not connected.</strong> Add the PVE host and API token in Setup, then re-check.
            </span>
            <Button variant="outline" size="sm" onClick={() => navigate('/settings')}>
              Open Setup
            </Button>
          </div>
        )}
        <details open={!r.infraDown}>
          <summary className="cursor-pointer text-xs text-muted-foreground">{r.infraDown ? 'Show individual checks' : 'Checks'}</summary>
          <div className="mt-2 divide-y divide-border">
            {row('PVE node', r.node)}
            {row('Clone storage', r.cloneStorage)}
            {row('Seed snippet storage', <span>{r.snippetStorage} <span className="text-xs text-muted-foreground">(not required: seeding uses the guest agent)</span></span>)}
            {r.preflightChecks.map((c, i) => row(c.detail, <Pill key={i} ok={c.ready} />))}
            {r.templateRows.map((t) => row(t.name, <Pill key={t.name} ok={t.ready} />))}
            {r.networkRows.length === 0 && row('Networks', 'None in this scenario')}
            {r.networkRows.map((n) => row(`${n.name} → ${n.bridge || 'unplanned'}${n.cidr ? ` (${n.cidr})` : ''}`, <Pill key={n.name} ok={n.ready} />))}
          </div>
          {!r.infraDown && r.errors.map((e, i) => (
            <p key={i} className="mt-2 rounded-md border border-danger/40 bg-danger/10 px-3 py-2 text-xs text-danger">{e}</p>
          ))}
          {r.conflicts.length > 0 && <p className="mt-2 rounded-md border border-danger/40 bg-danger/10 px-3 py-2 text-xs text-danger">Bridge plan conflicts: {r.conflicts.join(', ')}</p>}
        </details>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button variant="outline" size="sm" disabled={busy} onClick={() => readiness.refetch()}>Recheck</Button>
        <Button variant="outline" size="sm" disabled={busy} onClick={() => onBridges(true)}>Dry run bridges</Button>
        <Button variant="secondary" size="sm" disabled={busy} onClick={() => onBridges(false)}>Apply missing bridges</Button>
      </div>
    </div>
  );
}

function SnapshotsStep({ scenarioId, scenario }: { scenarioId: number | null; scenario: Scenario | undefined }) {
  const [jobId, setJobId] = useState<string | null>(null);
  const [building, setBuilding] = useState(false);

  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const autoBaseline = Boolean((scenario?.spec as any)?.spec?.provisioning?.auto_baseline);

  const progress = useQuery<Record<string, unknown>>({
    queryKey: ['baseline-progress', jobId],
    enabled: jobId !== null,
    queryFn: () => http.get<Record<string, unknown>>(`/api/v1/admin/progress/baseline/${jobId}`),
    refetchInterval: (q) => {
      const st = q.state.data?.status as string | undefined;
      return st === 'done' || st === 'error' ? false : 2000;
    },
  });

  const jobStatus = progress.data?.status as string | undefined;
  const message = progress.data?.message as string | undefined;
  const jobStep = progress.data?.step as string | undefined;
  const failed = jobStatus === 'error';
  const jobDone = jobStatus === 'done';

  const build = async () => {
    if (!scenarioId) return;
    setBuilding(true);
    try {
      const res = await http.post<{ job_id: string }>(`/api/v1/admin/build-baselines/${scenarioId}`, {});
      setJobId(res.job_id);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Failed to start baseline build');
    } finally {
      setBuilding(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="rounded-lg border border-border p-4">
        <div className="mb-2 flex items-center justify-between">
          <span className="font-medium">Range snapshots</span>
          {jobDone && <Pill ok={true} label="Built" />}
          {failed && <Pill ok={false} label="Failed" />}
          {!jobDone && !failed && jobId && <Pill ok={false} label="Building…" />}
        </div>
        <p className="text-sm text-muted-foreground">
          {autoBaseline
            ? 'This scenario supports fast provisioning. Building PVE snapshots now means future exercises restore in ~2 minutes instead of cloning from scratch (~15 min).'
            : 'Snapshots are optional. Without them the range clones fresh on every exercise. This scenario does not declare auto_baseline — you can still build snapshots manually.'}
        </p>
        {jobId && (
          <div className="mt-3 space-y-1">
            <p className={cn('text-sm', failed ? 'text-danger' : 'text-muted-foreground')}>
              {message ?? (jobDone ? 'Snapshots built successfully.' : 'Building…')}
            </p>
            {jobStep && !jobDone && !failed && <p className="text-xs text-muted-foreground">Step: {jobStep}</p>}
          </div>
        )}
      </div>
      {!jobId && (
        <Button variant="secondary" size="sm" disabled={building || !scenarioId} onClick={build}>
          {building ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
          Build range snapshots
        </Button>
      )}
      {jobId && !jobDone && !failed && (
        <p className="flex items-center gap-2 text-xs text-muted-foreground">
          <Loader2 className="h-3 w-3 animate-spin" /> Building snapshots — you can proceed to provision while this runs.
        </p>
      )}
      <p className="text-xs text-muted-foreground">
        Snapshots are optional. Click <strong>Prepare range</strong> below to provision without them.
      </p>
    </div>
  );
}

