import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Check, LoaderCircle } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { toast } from 'sonner';
import { errorText } from '@/api/errors';
import { http } from '@/api/http';
import { ErrorNote } from '@/components/ErrorNote';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import { Skeleton } from '@/components/ui/skeleton';
import { cn, formatWhen } from '@/lib/utils';

export interface UpdateInfo {
  current: string;
  current_build?: string;
  built_at: string;
  latest: string;
  latest_build?: string;
  latest_built_at: string;
  available: boolean;
  // Optional all the way: right after an update or going back, this page still talks to the other version.
  changes?: { features?: string[]; fixes?: string[]; other?: number };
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
      toast.error(errorText(e));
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
      toast.error(errorText(e));
    } finally {
      setSending(false);
    }
  };

  if (!info) return update.isError ? <ErrorNote title="The version could not be checked." error={update.error} onRetry={() => void update.refetch()} /> : <Skeleton className="h-40 w-full max-w-2xl" />;
  const stuck = !info.ready || Boolean(info.blocked) || busy || sending;
  return (
    <div className="grid max-w-2xl gap-4">
      {info.progress && <Progress progress={info.progress} offline={update.isError} />}
      <Card>
        <CardHeader><CardTitle>Version</CardTitle></CardHeader>
        <CardContent className="space-y-4">
          <p>
            This server runs <strong>{info.current || 'a local build'}</strong>
            <Built name={info.current} build={info.current_build} at={info.built_at} />.
          </p>
          {info.lookup_error ? (
            <p className="text-muted-foreground">{info.lookup_error}</p>
          ) : info.available ? (
            <div className="space-y-2">
              <p>
                <strong>{info.latest}</strong> is available<Built name={info.latest} build={info.latest_build} at={info.latest_built_at} />. It passed all automatic tests.
              </p>
              <Changes changes={info.changes} />
            </div>
          ) : (
            <p className="text-success">You have the newest version.</p>
          )}
          {info.blocked && !busy && <p role="status" className="font-medium">{info.blocked}</p>}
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

/** When a version was built and from which commit, in grey. */
function Built({ name, build, at }: { name: string; build?: string; at: string }) {
  const code = build && !name.includes(build) ? ` (${build})` : '';
  return <span className="text-muted-foreground">{code}{at && ` from ${formatWhen(at)}`}</span>;
}

function Changes({ changes }: { changes: UpdateInfo['changes'] }) {
  const groups = [['New', changes?.features ?? []], ['Fixed', changes?.fixes ?? []]] as const;
  const other = changes?.other ?? 0;
  const listed = groups.some(([, titles]) => titles.length > 0);
  return (
    <div className="max-h-72 space-y-3 overflow-auto text-sm">
      {groups.map(([heading, titles]) => titles.length > 0 && (
        <section key={heading} aria-label={heading}>
          <h3 className="font-semibold">{heading}</h3>
          <ul className="list-disc space-y-1 pl-5 text-muted-foreground">
            {titles.map((title, i) => <li key={i}>{title}</li>)}
          </ul>
        </section>
      ))}
      {other > 0 && <p className="text-muted-foreground">{listed ? 'Plus ' : ''}{other} internal {other === 1 ? 'change' : 'changes'}, such as docs and tests.</p>}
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
        <CardContent><p role="status" className={state === 'done' ? 'text-success' : state === 'refused' ? 'font-medium' : 'text-danger'}>{message}</p></CardContent>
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
