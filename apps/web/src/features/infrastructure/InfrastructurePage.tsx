import { Link } from 'react-router-dom';
import { useMe } from '@/api/hooks';
import { ErrorNote } from '@/components/ErrorNote';
import { PageHeader } from '@/components/PageHeader';
import { Chip } from '@/components/StatusChip';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { useNow } from '@/lib/useNow';
import { cn } from '@/lib/utils';
import { type Infrastructure, PROXMOX, gigabytes, percent, storageHolds, useInfrastructure } from './api';
import { Machines } from './Machines';
import { Networks, Section, Templates } from './RangeNeeds';

const linkClass = 'font-medium underline underline-offset-2';

function Tile({ label, value, note, alert }: { label: string; value: string; note?: string; alert?: boolean }) {
  return (
    <Card>
      <CardContent className="space-y-1">
        <div className="text-muted-foreground">{label}</div>
        <div className="text-lg font-semibold">{value}</div>
        {note && <div className={cn('text-sm', alert ? 'font-medium text-danger' : 'text-muted-foreground')}>{note}</div>}
      </CardContent>
    </Card>
  );
}

function Tiles({ data }: { data: Infrastructure }) {
  const connected = data.proxmox === 'connected';
  const ours = data.machines.filter((m) => m.used_for);
  const missing = ours.filter((m) => m.status === 'missing').length;
  const running = ours.filter((m) => m.status === 'running').length;
  // The node ranges are built on; without one, the numbers of several hosts would be a guess.
  const host = data.nodes.find((n) => n.name === data.node);
  return (
    <div className="mb-4 grid grid-cols-2 gap-4 lg:grid-cols-4">
      <Tile label="Proxmox" value={PROXMOX[data.proxmox].label} note={connected ? (data.node ? `Host ${data.node}` : 'Host not chosen') : undefined} />
      <Tile label="Range machines" value={connected ? (ours.length ? `${running} of ${ours.length} running` : 'None yet') : 'Not known'} note={missing ? `${missing} missing from Proxmox` : undefined} alert />
      <Tile label="Host memory" value={host?.memory_used != null && host.memory_total ? `${percent(host.memory_used / host.memory_total)} used` : 'Not known'} note={host?.memory_used != null && host.memory_total ? `${gigabytes(host.memory_total - host.memory_used)} free of ${gigabytes(host.memory_total)}` : undefined} />
      <Tile label="Host processor" value={host?.cpu != null ? `${percent(host.cpu)} used` : 'Not known'} note={host?.cores ? `${host.cores} cores` : undefined} />
    </div>
  );
}

function Storage({ data, retry }: { data: Infrastructure; retry?: () => void }) {
  const { items, error } = data.storage;
  return (
    <Section title="Storage" error={error} retry={retry} count={items.length} empty="Proxmox has no storage.">
      {items.map((s) => (
        <li key={s.name} className="space-y-1.5 py-3">
          <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
            <span className="flex items-center gap-2 font-medium">{s.name}{s.low && <Chip label="Almost full" tone="warning" />}</span>
            <span className="tabular-nums">{s.free != null && s.total ? `${gigabytes(s.free)} free of ${gigabytes(s.total)}` : 'Size not known'}</span>
          </div>
          {s.free != null && s.total ? (
            <div aria-hidden className="h-2 overflow-hidden rounded-full bg-muted">
              <div className={cn('h-full rounded-full', s.low ? 'bg-warning' : 'bg-foreground')} style={{ width: percent(1 - s.free / s.total) }} />
            </div>
          ) : null}
          {s.holds.length > 0 && <div className="text-sm text-muted-foreground">For {storageHolds(s.holds)}</div>}
        </li>
      ))}
    </Section>
  );
}

function Checked({ at }: { at: number }) {
  const seconds = Math.max(0, Math.round((useNow(5000) - at) / 1000));
  return <span className="text-sm text-muted-foreground">Checked {seconds < 10 ? 'just now' : seconds < 90 ? `${seconds} seconds ago` : `${Math.round(seconds / 60)} minutes ago`}</span>;
}

/** Can Proxmox carry an exercise? What runs, what is full and what is missing. */
export function InfrastructurePage() {
  const isAdmin = useMe().data?.role === 'admin';
  const { data, error, isError, isFetching, refetch, dataUpdatedAt } = useInfrastructure();
  const refresh = () => void refetch();
  const connected = data?.proxmox === 'connected';
  const retry = connected ? refresh : undefined;

  return (
    <>
      <PageHeader
        title="Infrastructure"
        description="The Proxmox host that runs the exercises, and what is on it."
        actions={
          <>
            {data && <Checked at={dataUpdatedAt} />}
            <Button variant="outline" size="sm" disabled={isFetching} onClick={refresh}>{isFetching ? 'Checking…' : 'Refresh'}</Button>
          </>
        }
      />
      {isError && <div className="mb-4"><ErrorNote title={data ? 'Could not refresh, so this may be out of date.' : 'The infrastructure could not be checked.'} error={error} onRetry={refresh} /></div>}
      {!data && !isError && (
        <div role="status" aria-label="Checking Proxmox" className="space-y-4">
          <Skeleton className="h-24 w-full" />
          <Skeleton className="h-48 w-full" />
        </div>
      )}
      {data && (
        <>
          {!connected && (
            <div role="alert" className="mb-4 rounded-lg border border-danger/40 bg-danger/10 px-4 py-3 text-danger">
              {PROXMOX[data.proxmox].help}{' '}
              {isAdmin ? <Link className={linkClass} to="/settings?tab=proxmox">Open the Proxmox settings</Link> : 'Ask an admin to look at it.'}
            </div>
          )}
          <Tiles data={data} />
          {data.nodes_error && <div className="mb-4"><ErrorNote title="Host memory and processor:" error={new Error(data.nodes_error)} onRetry={refresh} /></div>}
          <div className="grid items-start gap-4 lg:grid-cols-2">
            {connected && <Machines machines={data.machines} isAdmin={isAdmin} />}
            {connected && <Storage data={data} retry={retry} />}
            <div className={connected ? 'space-y-4' : 'contents'}>
              <Templates data={data} retry={retry} isAdmin={isAdmin} />
              <Networks data={data} retry={retry} isAdmin={isAdmin} />
            </div>
          </div>
        </>
      )}
    </>
  );
}
