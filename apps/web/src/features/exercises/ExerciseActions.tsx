import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { toast } from 'sonner';
import { drillsApi } from '@/api/drills';
import { busyDrillId, errorText } from '@/api/errors';
import { useMe } from '@/api/hooks';
import type { Drill } from '@/api/types';
import { Button } from '@/components/ui/button';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import { EditDrillDialog } from './EditDrillDialog';
import { availableActions } from './actions';
import { ROSTER_CHECK, startBlockers, useStartChecks } from './startChecks';

/** Lifecycle buttons for one exercise. Which ones appear depends on its status and range state. */
export function ExerciseActions({ drill, onRemoved }: { drill: Drill; onRemoved: () => void }) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const isAdmin = useMe().data?.role === 'admin'; // operators run exercises; only admins change them
  const [busy, setBusy] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<null | 'delete' | 'stop'>(null);
  const [editing, setEditing] = useState(false);
  const actions = availableActions(drill);
  const notStarted = drill.status === 'scheduled';
  const accounts = drill.environment_config?.keep_accounts ? '' : ' Accounts made for it are deleted.';
  // Why Start would be refused: the range checks the server enforces, shown before the click.
  const health = useStartChecks(drill.id, actions.start);
  const blockers = startBlockers(health.data?.checks);
  const needsRoster = blockers.some((c) => c.id === ROSTER_CHECK);

  // Start re-reads the checks first, so a roster fixed a moment ago is not held back by a stale list.
  const start = async () => {
    const fresh = await health.refetch();
    const unmet = startBlockers(fresh.data?.checks);
    if (unmet.length > 0) {
      toast.error(`Cannot start yet: ${unmet.map((c) => c.detail || c.label).join(' ')}`);
      return;
    }
    await run('start', 'Exercise started', () => drillsApi.start(drill.id));
  };

  const refresh = () => Promise.all([['drills'], ['drill-status', drill.id], ['environment-lock']].map((queryKey) => queryClient.invalidateQueries({ queryKey })));

  const run = async (key: string, label: string, fn: () => Promise<unknown>) => {
    setBusy(key);
    try {
      await fn();
      toast.success(label);
      await refresh();
    } catch (err) {
      const other = busyDrillId(err);
      toast.error(errorText(err), other && other !== drill.id ? { action: { label: 'View it', onClick: () => navigate(`/exercises?drill=${other}`) } } : undefined);
    } finally {
      setBusy(null);
      setConfirm(null);
    }
  };

  // Stopping can succeed while removing the machines fails, and then the range stays taken.
  const stop = async (key: 'stop' | 'cleanup', done: string) => {
    setBusy(key);
    try {
      const { cleanup_status } = await drillsApi.stop(drill.id);
      if (cleanup_status === 'failed') toast.error('Its machines could not be removed. Check Proxmox, then clean up again.');
      else toast.success(done);
    } catch (err) {
      toast.error(errorText(err));
    } finally {
      await refresh();
      setBusy(null);
      setConfirm(null);
    }
  };

  const duplicate = () =>
    run('duplicate', 'Exercise duplicated. This is the copy.', async () => {
      const { drill_id } = await drillsApi.duplicate(drill.id);
      await refresh();
      navigate(`/exercises?drill=${drill_id}`);
    });

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-2 empty:hidden">
        {actions.cleanup && (
          <Button size="sm" disabled={busy !== null} onClick={() => stop('cleanup', 'Machines removed')}>
            {busy === 'cleanup' ? 'Cleaning up…' : 'Clean up again'}
          </Button>
        )}
        {actions.prepare && (
          <Button size="sm" disabled={busy !== null} onClick={() => run('prepare', 'Range preparation started', () => drillsApi.prepare(drill.id))}>
            {actions.prepareLabel}
          </Button>
        )}
        {actions.start && (
          <Button size="sm" disabled={busy !== null} onClick={start}>
            Start
          </Button>
        )}
        {actions.pause && (
          <Button size="sm" variant="secondary" disabled={busy !== null} onClick={() => run('pause', 'Exercise paused', () => drillsApi.pause(drill.id))}>
            Pause
          </Button>
        )}
        {actions.resume && (
          <Button size="sm" disabled={busy !== null} onClick={() => run('resume', 'Exercise resumed', () => drillsApi.resume(drill.id))}>
            Resume
          </Button>
        )}
        {actions.stop && (
          <Button size="sm" variant="outline" disabled={busy !== null} onClick={() => setConfirm('stop')}>
            {notStarted ? 'Cancel exercise' : 'Stop'}
          </Button>
        )}
      </div>
      {actions.start && blockers.length > 0 && (
        <div role="status" className="space-y-2 rounded-md border border-warning/40 bg-warning/10 p-2 text-xs">
          <div className="font-semibold">Start will be refused until:</div>
          <ul className="list-disc pl-4">
            {blockers.map((c) => (
              <li key={c.id ?? c.label}>{c.detail || c.label}</li>
            ))}
          </ul>
          {needsRoster && (
            <Button size="sm" variant="outline" asChild>
              <Link to={`/players?drill=${drill.id}`}>Add players</Link>
            </Button>
          )}
        </div>
      )}
      <div className="flex flex-wrap gap-2 empty:hidden">
        {isAdmin && actions.edit && (
          <Button size="sm" variant="outline" onClick={() => setEditing(true)}>
            Edit
          </Button>
        )}
        {isAdmin && (
          <Button size="sm" variant="outline" disabled={busy !== null} onClick={duplicate}>
            Duplicate
          </Button>
        )}
        {isAdmin && actions.remove && (
          <Button size="sm" variant="outline" className="text-danger" disabled={busy !== null} onClick={() => setConfirm('delete')}>
            Delete
          </Button>
        )}
      </div>
      {/* Mounted per opening, so it always starts from the exercise's current values. */}
      {editing && <EditDrillDialog drill={drill} onClose={() => setEditing(false)} />}
      <ConfirmDialog
        open={confirm === 'stop'}
        title={notStarted ? 'Cancel this exercise for good?' : 'Stop this exercise?'}
        description={
          notStarted
            ? `It moves to the archive and cannot be started later. Its machines are removed.${accounts} To play it another time, duplicate it.`
            : `Players lose access and the machines are removed.${accounts} A stopped exercise cannot be started again.`
        }
        confirmLabel={notStarted ? 'Cancel exercise' : 'Stop exercise'}
        cancelLabel={notStarted ? 'Keep it' : 'Keep it running'}
        destructive
        busy={busy === 'stop'}
        onCancel={() => setConfirm(null)}
        onConfirm={() => stop('stop', notStarted ? 'Exercise cancelled' : 'Exercise stopped')}
      />
      <ConfirmDialog
        open={confirm === 'delete'}
        title="Delete this exercise?"
        description={notStarted ? `It is removed from the list.${accounts} This cannot be undone.` : 'It is removed from the list, and so is its report. This cannot be undone.'}
        confirmLabel="Delete"
        destructive
        busy={busy === 'delete'}
        onCancel={() => setConfirm(null)}
        onConfirm={() => run('delete', 'Exercise deleted', async () => { await drillsApi.remove(drill.id); onRemoved(); })}
      />
    </div>
  );
}
