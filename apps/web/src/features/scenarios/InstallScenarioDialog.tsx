import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Loader2 } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Dialog, DialogBody, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Skeleton } from '@/components/ui/skeleton';
import { cn } from '@/lib/utils';
import { installStatusLabel, installStatusTone, scenarioInstallApi } from './install';

const errText = (e: unknown) => (e instanceof Error ? e.message : 'Request failed');

export function InstallScenarioDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const qc = useQueryClient();
  const [job, setJob] = useState<{ name: string; id: string; action: 'install' | 'uninstall' } | null>(null);
  const [confirming, setConfirming] = useState<string | null>(null);
  const [removeTemplates, setRemoveTemplates] = useState(false);
  const notified = useRef<string | null>(null);

  const list = useQuery({
    queryKey: ['scenarios', 'installable'],
    queryFn: () => scenarioInstallApi.list(),
    enabled: open,
    staleTime: 0,
  });

  const progress = useQuery({
    queryKey: ['scenario-install-progress', job?.id],
    enabled: open && Boolean(job?.id),
    queryFn: () => scenarioInstallApi.progress(job!.id),
    refetchInterval: (q) => {
      const status = q.state.data?.status;
      return status === 'done' || status === 'error' ? false : 2000;
    },
  });

  const jobStatus = progress.data?.status;
  const running = Boolean(job && jobStatus !== 'done' && jobStatus !== 'error');

  useEffect(() => {
    if (!job || !progress.data) return;
    const status = progress.data.status;
    if ((status === 'done' || status === 'error') && notified.current !== job.id) {
      notified.current = job.id;
      if (status === 'done') {
        toast.success(job.action === 'uninstall' ? `Scenario ${job.name} uninstalled` : `Scenario ${job.name} installed`);
      } else {
        toast.error(progress.data.message || progress.data.error || `Failed to ${job.action === 'uninstall' ? 'uninstall' : 'install'} ${job.name}`);
      }
      void qc.invalidateQueries({ queryKey: ['scenarios'] });
    }
  }, [job, progress.data, qc]);

  const install = async (name: string) => {
    try {
      setConfirming(null);
      setJob({ name, id: '', action: 'install' });
      notified.current = null;
      const res = await scenarioInstallApi.install(name);
      setJob({ name, id: res.job_id, action: 'install' });
    } catch (e) {
      setJob(null);
      toast.error(errText(e));
    }
  };

  const uninstall = async (name: string) => {
    try {
      setConfirming(null);
      setJob({ name, id: '', action: 'uninstall' });
      notified.current = null;
      const res = await scenarioInstallApi.uninstall(name, { remove_templates: removeTemplates });
      setJob({ name, id: res.job_id, action: 'uninstall' });
    } catch (e) {
      setJob(null);
      toast.error(errText(e));
    }
  };

  const scenarios = list.data?.scenarios ?? [];

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent wide>
        <DialogHeader>
          <DialogTitle>Install scenarios</DialogTitle>
          <DialogDescription>
            Install a scenario from the repository catalog: sync its YAML into the database, bake missing Linux templates, and build
            snapshot baselines when the host has capacity. Uninstall archives the scenario and removes its snapshot baselines.
          </DialogDescription>
        </DialogHeader>
        <DialogBody className="space-y-3">
          {list.isLoading ? (
            <Skeleton className="h-28 w-full" />
          ) : list.isError ? (
            <p role="alert" className="text-danger">
              Could not load scenarios: {errText(list.error)}
            </p>
          ) : list.data?.templates_error ? (
            <p className="rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-sm text-warning">
              Proxmox templates could not be inspected: {list.data.templates_error}
            </p>
          ) : null}
          {list.data?.errors?.length ? (
            <ul className="list-disc pl-5 text-xs text-warning">
              {list.data.errors.map((error, index) => (
                <li key={index}>{error}</li>
              ))}
            </ul>
          ) : null}
          {!list.isLoading && !list.isError && scenarios.length === 0 ? (
            <p className="py-6 text-center text-muted-foreground">No scenario files found under scenarios/.</p>
          ) : (
            <ul className="space-y-3">
              {scenarios.map((scenario) => {
                const activeJob = job?.name === scenario.name ? job : null;
                const finalProgress = activeJob && progress.data?.status && (progress.data.status === 'done' || progress.data.status === 'error') ? progress.data : null;
                const meta = [
                  scenario.version != null ? `v${scenario.version}` : null,
                  scenario.duration_min ? `${scenario.duration_min} min` : null,
                  scenario.auto_baseline ? 'snapshot baselines' : 'no baseline required',
                ].filter(Boolean);
                return (
                  <li key={scenario.name} className="rounded-lg border border-border p-4">
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-medium">{scenario.title || scenario.name}</span>
                          <span className="text-xs text-muted-foreground">{scenario.name}</span>
                          <span className={cn('text-xs font-medium', installStatusTone(scenario))}>{installStatusLabel(scenario)}</span>
                        </div>
                        <div className="mt-1 text-xs text-muted-foreground">{meta.join(' · ')}</div>
                        <div className="mt-2 text-xs text-muted-foreground">
                          Templates:{' '}
                          {scenario.templates.ready
                            ? `${scenario.templates.required.length} ready`
                            : `missing ${scenario.templates.missing.join(', ') || 'unknown'}`}
                          {scenario.auto_baseline ? ` · Baselines: ${scenario.baselines.state}${scenario.baselines.detail ? ` (${scenario.baselines.detail})` : ''}` : ''}
                          {scenario.installed && scenario.db_version != null ? ` · Installed v${scenario.db_version}` : ''}
                        </div>
                      </div>
                      <div className="flex flex-wrap items-center gap-2">
                        <Button
                          size="sm"
                          variant={scenario.ready ? 'outline' : 'primary'}
                          disabled={running}
                          onClick={() => install(scenario.name)}
                        >
                          {activeJob && running && job?.action === 'install' ? <Loader2 className="mr-1 h-3.5 w-3.5 animate-spin" /> : null}
                          {scenario.ready ? 'Reinstall' : scenario.status === 'update_available' ? 'Update' : 'Install'}
                        </Button>
                        {scenario.installed && (
                          <Button
                            size="sm"
                            variant="outline"
                            className="text-danger hover:text-danger"
                            disabled={running}
                            onClick={() => {
                              setRemoveTemplates(false);
                              setConfirming(scenario.name);
                            }}
                          >
                            Uninstall
                          </Button>
                        )}
                      </div>
                    </div>
                    {confirming === scenario.name && (
                      <div className="mt-3 space-y-2 rounded-md border border-danger/40 bg-danger/5 px-3 py-2 text-xs">
                        <p>
                          Uninstall <strong>{scenario.title || scenario.name}</strong>? This removes it from the active catalog and stops/deletes
                          its snapshot baselines.
                        </p>
                        <label className="flex items-center gap-2">
                          <input type="checkbox" checked={removeTemplates} onChange={(e) => setRemoveTemplates(e.target.checked)} />
                          Also remove auto-bake templates used only by this scenario
                        </label>
                        <div className="flex justify-end gap-2">
                          <Button size="sm" variant="ghost" onClick={() => setConfirming(null)}>
                            Cancel
                          </Button>
                          <Button size="sm" className="bg-danger text-white hover:bg-danger/90" onClick={() => uninstall(scenario.name)}>
                            Uninstall
                          </Button>
                        </div>
                      </div>
                    )}
                    {activeJob && running && (
                      <div className="mt-3 flex items-start gap-2 rounded-md bg-muted px-3 py-2 text-xs text-muted-foreground">
                        <Loader2 className="mt-0.5 h-3.5 w-3.5 shrink-0 animate-spin" />
                        <div>
                          <div>{progress.data?.message || (job?.action === 'uninstall' ? 'Starting uninstall…' : 'Starting install…')}</div>
                          {progress.data?.step && <div className="mt-0.5 opacity-75">Step: {progress.data.step}</div>}
                        </div>
                      </div>
                    )}
                    {job && !activeJob && running && (
                      <div className="mt-3 flex items-center gap-2 text-xs text-muted-foreground">
                        <Loader2 className="h-3 w-3 animate-spin" /> Another scenario is {job?.action === 'uninstall' ? 'uninstalling' : 'installing'}…
                      </div>
                    )}
                    {finalProgress && (
                      <div
                        className={cn(
                          'mt-3 space-y-1 rounded-md px-3 py-2 text-xs',
                          finalProgress.status === 'error' ? 'bg-danger/10 text-danger' : 'bg-success/10 text-success',
                        )}
                      >
                        <div>{finalProgress.message || (finalProgress.status === 'done' ? 'Installed.' : 'Install failed.')}</div>
                        {(finalProgress.warnings ?? finalProgress.result?.warnings ?? []).map((warning, index) => (
                          <div key={index} className="text-warning">
                            {warning}
                          </div>
                        ))}
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </DialogBody>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Close
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
