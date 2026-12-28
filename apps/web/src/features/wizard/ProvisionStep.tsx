import { AlertTriangle, CheckCircle2, Loader2, XCircle } from 'lucide-react';
import type { DrillStatus } from '@/api/types';
import { cn } from '@/lib/utils';
import type { RangeCheck } from '../exercises/startChecks';
import { type ProvisionPhase, buildTime, machineName, machineState } from './provision';

interface Props {
  phase: ProvisionPhase;
  assets: NonNullable<DrillStatus['provision']>['assets'];
  /** null when no build ever ran. */
  elapsedMs: number | null;
  /** The readiness checks have not answered yet. */
  checking: boolean;
  failedChecks: RangeCheck[];
}

/** How the build is going, or what stopped it, and every machine in the range. */
export function ProvisionStep({ phase, assets, elapsedMs, checking, failedChecks }: Props) {
  const bad = phase.failed || phase.stopped;
  const building = !phase.terminal;
  const Icon = building ? Loader2 : bad ? XCircle : phase.validationFailed ? AlertTriangle : CheckCircle2;
  return (
    <div className="space-y-4">
      <section
        aria-label="Build progress"
        className={cn(
          'space-y-3 rounded-lg border p-4',
          building ? 'border-border' : bad ? 'border-danger/40 bg-danger/10' : phase.validationFailed ? 'border-warning/50 bg-warning/10' : 'border-success/40 bg-success/10',
        )}
      >
        <div className="flex items-start gap-3">
          <Icon aria-hidden className={cn('mt-0.5 h-5 w-5 shrink-0', building ? 'animate-spin text-primary' : bad ? 'text-danger' : phase.validationFailed ? 'text-warning' : 'text-success')} />
          <div role="status" className="min-w-0 flex-1 space-y-1">
            <div className="font-semibold">{phase.title}</div>
            {phase.detail && <p className="break-words text-muted-foreground">{phase.detail}</p>}
            {phase.ready && <p className="text-muted-foreground">The exercise has not started yet. Press Start exercise when everyone is in.</p>}
            {phase.validationFailed && (
              <>
                {failedChecks.length > 0 && (
                  <ul className="list-disc space-y-0.5 pl-4">
                    {failedChecks.map((c) => (
                      <li key={c.id ?? c.label}>
                        {c.label}
                        {c.detail ? <span className="text-muted-foreground">: {c.detail}</span> : null}
                      </li>
                    ))}
                  </ul>
                )}
                <p className="text-muted-foreground">{failedChecks.length > 0 ? 'These are checked again every few seconds. You can start once they pass.' : checking ? 'Checking again…' : 'The checks pass now.'}</p>
              </>
            )}
          </div>
          {!phase.stopped && elapsedMs !== null && <span className="shrink-0 whitespace-nowrap text-xs text-muted-foreground">{phase.ready || phase.validationFailed ? 'Built in ' : ''}{buildTime(elapsedMs)}</span>}
        </div>
        {building && phase.total > 0 && (
          <div className="h-2 overflow-hidden rounded-full bg-muted" role="progressbar" aria-label="Machines running" aria-valuenow={phase.running} aria-valuemin={0} aria-valuemax={phase.total}>
            <div className="h-full rounded-full bg-primary transition-all" style={{ width: `${(phase.running / phase.total) * 100}%` }} />
          </div>
        )}
      </section>
      {assets.length > 0 && (
        <ul aria-label="Machines" className="divide-y divide-border rounded-lg border border-border">
          {assets.map((a, i) => (
            <li key={`${a.role}-${i}`} className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 px-3 py-2 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_7rem]">
              <span className="font-medium">{machineName(a.role)}</span>
              <span className="order-last text-xs text-muted-foreground sm:order-none">{a.pve_vmid ? `VM ${a.pve_vmid}${a.ip ? ` · ${a.ip}` : ''}` : building ? 'Not created yet' : ''}</span>
              <span className={cn('text-right text-xs', a.status === 'running' ? 'text-success' : a.status === 'failed' || a.status === 'orphaned' ? 'text-danger' : 'text-muted-foreground')}>{!building && !a.pve_vmid ? 'Not created' : machineState(a.status)}</span>
              {a.error && <span className="order-last col-span-full text-xs text-danger">{a.error}</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
