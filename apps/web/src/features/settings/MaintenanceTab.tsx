import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { toast } from 'sonner';
import { errorText } from '@/api/errors';
import { ErrorNote } from '@/components/ErrorNote';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import { Skeleton } from '@/components/ui/skeleton';
import { type Orphan, adminApi, formatDuration, useHealth, useOrphans } from './api';
import { Row } from './Row';

const keyOf = (m: Orphan) => `${m.pve_node}/${m.pve_vmid}/${m.asset_id}`;
const nameOf = (m: Orphan) => `${m.pve_name || m.role || 'machine'} (${m.pve_vmid ?? 'no number'})`;

export function MaintenanceTab() {
  const health = useHealth();
  return (
    <div className="grid items-start gap-4 lg:grid-cols-2">
      <Card>
        <CardHeader><CardTitle>This server</CardTitle></CardHeader>
        <CardContent>
          {health.isError ? (
            <ErrorNote title="OxBlood does not answer." error={health.error} onRetry={() => void health.refetch()} />
          ) : !health.data ? (
            <Skeleton className="h-24 w-full" />
          ) : (
            <div className="divide-y divide-border">
              <Row k="OxBlood" v={<span className="text-success">Working</span>} />
              <Row k="Database" v={health.data.database ? <span className="text-success">Working</span> : <span className="text-danger">Not answering</span>} />
              <Row k="Version" v={health.data.version} />
            </div>
          )}
        </CardContent>
      </Card>
      <UnusedMachines />
    </div>
  );
}

function UnusedMachines() {
  const qc = useQueryClient();
  const orphans = useOrphans();
  const [chosen, setChosen] = useState<ReadonlySet<string>>(new Set());
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState<string[]>([]);
  const items = orphans.data ?? [];
  const picked = items.filter((m) => chosen.has(keyOf(m)));

  const toggle = (key: string) => {
    const next = new Set(chosen);
    if (!next.delete(key)) next.add(key);
    setChosen(next);
  };
  const remove = async () => {
    setBusy(true);
    setFailed([]);
    try {
      const result = await adminApi.cleanupOrphans(picked);
      const problems = (result.failed ?? []).map((f) => `Machine ${f.pve_vmid ?? ''}: ${f.error || 'no reason given'}`);
      setFailed(problems);
      const done = result.destroyed ?? 0;
      if (done > 0) toast.success(`${done} machine${done === 1 ? '' : 's'} removed`);
      else if (problems.length === 0) toast.info('Nothing was removed. The list may have changed.');
      setChosen(new Set());
      await qc.invalidateQueries({ queryKey: ['orphans'] });
    } catch (e) {
      toast.error(errorText(e));
    } finally {
      setBusy(false);
      setAsking(false);
    }
  };

  return (
    <Card>
      <CardHeader><CardTitle>Unused machines</CardTitle></CardHeader>
      <CardContent className="space-y-3">
        <p className="text-muted-foreground">Machines this OxBlood made in Proxmox and no longer needs. Anything else on the host is never listed.</p>
        {orphans.isError ? (
          <ErrorNote error={orphans.error} onRetry={() => void orphans.refetch()} />
        ) : orphans.isLoading ? (
          <div role="status" aria-label="Looking for unused machines"><Skeleton className="h-16 w-full" /></div>
        ) : items.length === 0 ? (
          <p>There are none.</p>
        ) : (
          <>
            <label className="flex items-center gap-2 font-medium">
              <input type="checkbox" checked={picked.length === items.length} onChange={(e) => setChosen(new Set(e.target.checked ? items.map(keyOf) : []))} />
              All {items.length}
            </label>
            <ul className="divide-y divide-border border-y border-border">
              {items.map((m) => (
                <li key={keyOf(m)}>
                  <label className="flex items-start gap-2 py-2">
                    <input type="checkbox" className="mt-1" checked={chosen.has(keyOf(m))} onChange={() => toggle(keyOf(m))} />
                    <span className="min-w-0">
                      <span className="block font-medium [overflow-wrap:anywhere]">{nameOf(m)}</span>
                      <span className="block text-sm text-muted-foreground">{m.reason}{m.age_seconds ? `, unused for ${formatDuration(m.age_seconds)}` : ''}</span>
                    </span>
                  </label>
                </li>
              ))}
            </ul>
            <Button variant="outline" className="text-danger" disabled={busy || picked.length === 0} onClick={() => setAsking(true)}>Remove {picked.length || ''} chosen</Button>
          </>
        )}
        {failed.length > 0 && (
          <div role="alert" className="rounded-lg border border-danger/40 bg-danger/10 px-4 py-3 text-danger">
            <b className="font-semibold">Not removed:</b>
            <ul className="list-disc pl-5">{failed.map((f) => <li key={f} className="break-words">{f}</li>)}</ul>
          </div>
        )}
      </CardContent>
      <ConfirmDialog
        open={asking}
        title={`Remove ${picked.length} machine${picked.length === 1 ? '' : 's'}?`}
        description={`They are stopped and deleted from Proxmox for good: ${picked.map(nameOf).join(', ')}.`}
        confirmLabel="Remove"
        destructive
        busy={busy}
        onCancel={() => setAsking(false)}
        onConfirm={() => void remove()}
      />
    </Card>
  );
}
