import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Check, LoaderCircle } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { toast } from 'sonner';
import { http } from '@/api/http';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import { Skeleton } from '@/components/ui/skeleton';
import { cn, formatWhen } from '@/lib/utils';

export interface UpdateInfo {
  current: string;
  built_at: string;
  latest: string;
  latest_built_at: string;
  available: boolean;
  changes: string[];
  lookup_error: string | null;
  previous: string;
  ready: boolean;
  blocked: string | null;
  progress: { state: string; action: string; step: string; target: string; message: string; updated_at: string } | null;
}

const URL = '/api/v1/admin/update';
const KEY = ['app-update'];
const STEPS = [
  ['download', 'Download the new version'],
  ['backup', 'Back up the database'],
  ['restart', 'Restart OxBlood'],
  ['verify', 'Check that it works'],
] as const;

export const isBusy = (info?: UpdateInfo) => info?.progress?.state === 'requested' || info?.progress?.state === 'running';

/** Settings > Updates: which version runs, whether there is a newer one, and the progress of an update. */
export function UpdatesTab({ reload = () => window.location.reload() }: { reload?: () => void }) {
  const qc = useQueryClient();
  const update = useQuery({
    queryKey: KEY,
    queryFn: () => http.get<UpdateInfo>(URL),
    retry: false,
    refetchInterval: (query) => (isBusy(query.state.data) ? 2_000 : 30_000),
  });
  const [confirm, setConfirm] = useState<'update' | 'back' | null>(null);
  const [sending, setSending] = useState(false);
  const info = update.data;
  const busy = isBusy(info);

  // The page itself belongs to the old version, so load the new one once the update that was watched here is over.
  const watched = useRef('');
  useEffect(() => {
    if (!info) return;
    if (busy) watched.current ||= info.current;
    else if (watched.current) {
      if (info.current !== watched.current) reload();
      watched.current = '';
    }
  }, [info, busy, reload]);

  const start = async (action: 'update' | 'back') => {
    setSending(true);
    try {
      await http.post(URL, { action, version: action === 'update' ? info?.latest : '' });
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Request failed');
    } finally {
      await qc.invalidateQueries({ queryKey: KEY });
      setSending(false);
      setConfirm(null);
    }
  };
  const checkAgain = async () => {
    setSending(true);
    try {
      qc.setQueryData(KEY, await http.get<UpdateInfo>(`${URL}?refresh=true`));
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Request failed');
    } finally {
      setSending(false);
    }
  };

  if (!info) return update.isError ? <p className="text-danger">{update.error.message}</p> : <Skeleton className="h-40 w-full max-w-2xl" />;
  const stuck = !info.ready || Boolean(info.blocked) || busy || sending;
  return (
    <div className="grid max-w-2xl gap-4">
      {info.progress && <Progress progress={info.progress} offline={update.isError} />}
      <Card>
        <CardHeader><CardTitle>Version</CardTitle></CardHeader>
        <CardContent className="space-y-4">
          <p>
            This server runs <strong>{info.current || 'a local build'}</strong>
            {info.built_at && <span className="text-muted-foreground"> from {formatWhen(info.built_at)}</span>}.
          </p>
          {info.lookup_error ? (
            <p className="text-muted-foreground">{info.lookup_error}</p>
          ) : info.available ? (
            <div className="space-y-2">
              <p>
                <strong>{info.latest}</strong> is available<span className="text-muted-foreground"> from {formatWhen(info.latest_built_at)}</span>. It passed all automatic tests.
              </p>
              {info.changes.length > 0 && (
                <ul aria-label="What changed" className="max-h-60 list-disc space-y-1 overflow-auto pl-5 text-sm text-muted-foreground">
                  {info.changes.map((title, i) => <li key={i}>{title}</li>)}
                </ul>
              )}
            </div>
          ) : (
            <p className="text-success">You have the newest version.</p>
          )}
          {info.blocked && !busy && <p role="status" className="text-warning">{info.blocked}</p>}
          {!info.ready && (
            <p className="text-sm text-muted-foreground">
              To update from this page, run this once on the server, as root: <code className="rounded bg-muted px-1.5 py-0.5">scripts/update.sh --setup</code>
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            {info.available && <Button disabled={stuck} onClick={() => setConfirm('update')}>Update now</Button>}
            <Button variant="outline" disabled={busy || sending} onClick={checkAgain}>Check again</Button>
            {info.previous && info.previous !== info.current && (
              <Button variant="outline" disabled={stuck} onClick={() => setConfirm('back')}>Go back to {info.previous}</Button>
            )}
          </div>
        </CardContent>
      </Card>
      <ConfirmDialog
        open={confirm !== null}
        title={confirm === 'back' ? `Go back to ${info.previous}?` : `Update to ${info.latest}?`}
        description="OxBlood backs up its database and restarts, so it is away for about a minute. The range machines are not touched. If the other version does not start, the current one comes back by itself."
        confirmLabel={confirm === 'back' ? 'Go back' : 'Update now'}
        busy={sending}
        onCancel={() => setConfirm(null)}
        onConfirm={() => confirm && start(confirm)}
      />
    </div>
  );
}

function Progress({ progress, offline }: { progress: NonNullable<UpdateInfo['progress']>; offline: boolean }) {
  const { state, step, message, updated_at } = progress;
  const running = state === 'requested' || state === 'running';
  const at = STEPS.findIndex(([key]) => key === step);
  if (!running) {
    return (
      <Card>
        <CardHeader><CardTitle>Last update</CardTitle>{updated_at && <span className="text-xs text-muted-foreground">{formatWhen(updated_at)}</span>}</CardHeader>
        <CardContent><p role="status" className={state === 'done' ? 'text-success' : state === 'refused' ? 'text-warning' : 'text-danger'}>{message}</p></CardContent>
      </Card>
    );
  }
  return (
    <Card>
      <CardHeader><CardTitle>{step === 'rollback' ? 'Going back' : 'Updating'}</CardTitle></CardHeader>
      <CardContent className="space-y-3">
        <p role="status">{offline ? 'OxBlood is restarting. This page reconnects by itself.' : `${message}…`}</p>
        {step !== 'rollback' && (
          <ol className="space-y-1.5 text-sm">
            {STEPS.map(([key, text], i) => (
              <li key={key} aria-current={i === at ? 'step' : undefined} className={cn('flex items-center gap-2', i > at && 'text-muted-foreground')}>
                <span className="grid h-4 w-4 place-items-center">
                  {i < at ? <Check className="h-4 w-4 text-success" /> : i === at ? <LoaderCircle className="h-4 w-4 animate-spin" /> : <span className="h-1.5 w-1.5 rounded-full bg-border" />}
                </span>
                {text}
              </li>
            ))}
          </ol>
        )}
      </CardContent>
    </Card>
  );
}
