import { useQuery } from '@tanstack/react-query';
import { Loader2 } from 'lucide-react';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { ErrorNote } from '@/components/ErrorNote';
import { Chip } from '@/components/StatusChip';
import { Button } from '@/components/ui/button';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import { Dialog, DialogBody, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Skeleton } from '@/components/ui/skeleton';
import { cn } from '@/lib/utils';
import { installAction, isRunning, readinessChip, savedMachinesText, scenarioInstallApi, type InstallableScenario, type ScenarioJob } from './install';

type Start = (name: string, title: string, action: 'install' | 'uninstall') => Promise<void>;
type Ask = { scenario: InstallableScenario; action: 'install' | 'uninstall'; text: string; label: string };

/** Admins add, update and remove the scenarios that come with OxBlood. */
export function ScenariosDialog({ open, onOpenChange, job, running, start }: { open: boolean; onOpenChange: (open: boolean) => void; job: ScenarioJob | null; running: boolean; start: Start }) {
  const [ask, setAsk] = useState<Ask | null>(null);
  const list = useQuery({ queryKey: ['scenarios', 'installable'], queryFn: scenarioInstallApi.list, enabled: open, staleTime: 0 });
  const offline = list.data?.templates_error;
  const scenarios = list.data?.scenarios ?? [];

  return (
    <>
      <Dialog open={open} onOpenChange={onOpenChange}>
        <DialogContent wide>
          <DialogHeader>
            <DialogTitle>Manage scenarios</DialogTitle>
            <DialogDescription>
              Installing adds the organization and saves a ready-made copy of its machines in Proxmox, so exercises start quickly. You can close this window while it works.
            </DialogDescription>
          </DialogHeader>
          <DialogBody className="space-y-3">
            {list.isLoading && <Skeleton className="h-28 w-full" />}
            {list.isError && <ErrorNote title="The scenarios could not be loaded." error={list.error} onRetry={() => void list.refetch()} />}
            {offline && (
              <div role="status" className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-warning bg-warning/10 px-3 py-2">
                <span className="min-w-0">{offline} Nothing can be installed or removed until then.</span>
                <Button size="sm" variant="outline" disabled={list.isFetching} onClick={() => void list.refetch()}>Try again</Button>
              </div>
            )}
            {list.data?.errors?.map((error) => (
              <p key={error} className="break-words rounded-md border border-warning bg-warning/10 px-3 py-2 text-xs">{error}</p>
            ))}
            {list.data && scenarios.length === 0 && <p className="py-6 text-center text-muted-foreground">This version of OxBlood has no scenarios to install.</p>}
            <ul className="space-y-3">
              {scenarios.map((s) => (
                <ScenarioRow key={s.name} scenario={s} job={job?.scenario === s.name ? job : null} locked={running || Boolean(offline)} offline={Boolean(offline)} start={start} onAsk={setAsk} />
              ))}
            </ul>
          </DialogBody>
          <DialogFooter>
            <Button variant="outline" onClick={() => onOpenChange(false)}>
              Close
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      <ConfirmDialog
        open={ask !== null}
        destructive
        title={ask ? `${ask.label} ${ask.scenario.title}?` : ''}
        description={ask?.text}
        confirmLabel={ask?.label}
        onCancel={() => setAsk(null)}
        onConfirm={() => {
          if (ask) void start(ask.scenario.name, ask.scenario.title, ask.action);
          setAsk(null);
        }}
      />
    </>
  );
}

function ScenarioRow({ scenario: s, job, locked, offline, start, onAsk }: { scenario: InstallableScenario; job: ScenarioJob | null; locked: boolean; offline: boolean; start: Start; onAsk: (ask: Ask) => void }) {
  const action = installAction(s);
  const chip = offline && s.installed ? { label: 'Installed', tone: 'neutral' as const } : readinessChip(s.status);
  const versions = s.installed && s.db_version !== s.version ? `Version ${s.db_version} is installed, version ${s.version} is available.` : `Version ${s.version ?? 1}, ${s.vm_count} machines.`;
  const missing = !offline && s.templates.bakeable.length > 0 ? `Installing also makes these machine templates: ${s.templates.bakeable.join(', ')}.` : null;
  const removal = 'It disappears from Organizations and its saved machines are deleted from Proxmox. Finished exercises keep their results. You can install it again later, but its machines then have to be built again.';
  return (
    <li className="rounded-lg border border-border p-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1 basis-64 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-medium">{s.title}</span>
            <Chip {...chip} />
          </div>
          <p className="text-xs text-muted-foreground">{[versions, savedMachinesText(s), missing].filter(Boolean).join(' ')}</p>
          {!offline && action?.blocked && <p className="text-xs">{action.blocked}</p>}
          {s.exercises.length > 0 && (
            <p className="text-xs">
              Needed by{' '}
              {s.exercises.map((e, i) => (
                <span key={e.id}>
                  {i > 0 && ', '}
                  <Link className="font-medium underline" to={`/exercises?drill=${e.id}`}>{e.title}</Link>
                </span>
              ))}
              , so it cannot be uninstalled now.
            </p>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {action && (
            <Button
              size="sm"
              disabled={locked || action.blocked !== null}
              onClick={() => (action.confirm ? onAsk({ scenario: s, action: 'install', text: action.confirm, label: action.label }) : void start(s.name, s.title, 'install'))}
            >
              {action.label}
            </Button>
          )}
          {s.installed && (
            <Button size="sm" variant="outline" disabled={locked || s.exercises.length > 0} onClick={() => onAsk({ scenario: s, action: 'uninstall', text: removal, label: 'Uninstall' })}>
              Uninstall
            </Button>
          )}
        </div>
      </div>
      {job && <JobNote job={job} />}
    </li>
  );
}

function JobNote({ job }: { job: ScenarioJob }) {
  const busy = isRunning(job);
  const bad = job.status === 'error';
  const warned = !busy && !bad && Boolean(job.warnings?.length);
  return (
    <div role={bad ? 'alert' : 'status'} className={cn('mt-3 flex items-start gap-2 rounded-md border px-3 py-2 text-xs', bad ? 'border-danger bg-danger/10' : warned ? 'border-warning bg-warning/10' : busy ? 'border-border bg-muted' : 'border-success bg-success/10')}>
      {busy && <Loader2 className="mt-0.5 h-3.5 w-3.5 shrink-0 animate-spin" aria-hidden />}
      <div className="min-w-0 space-y-1 break-words">
        <p>{job.message}</p>
        {job.warnings?.map((w) => <p key={w}>{w}</p>)}
      </div>
    </div>
  );
}
