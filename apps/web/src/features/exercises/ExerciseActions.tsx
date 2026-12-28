import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { drillsApi } from '@/api/drills';
import { useMe } from '@/api/hooks';
import type { Drill } from '@/api/types';
import { Button } from '@/components/ui/button';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import { EditDrillDialog } from './EditDrillDialog';
import { StartBlockers } from './StartBlockers';
import { StopDialog } from './StopDialog';
import { useLifecycle } from './useLifecycle';

/** Lifecycle buttons for one exercise. Which ones appear depends on its status and range state. */
export function ExerciseActions({ drill, onRemoved }: { drill: Drill; onRemoved: () => void }) {
  const navigate = useNavigate();
  const { actions, blockers, busy, refresh, run, start, stop } = useLifecycle(drill);
  const isAdmin = useMe().data?.role === 'admin'; // operators run exercises; only admins change them
  const [confirm, setConfirm] = useState<null | 'delete' | 'stop'>(null);
  const [editing, setEditing] = useState(false);
  const notStarted = drill.status === 'scheduled';
  const accounts = drill.environment_config?.keep_accounts ? '' : ' Accounts made for it are deleted.';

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
      <StartBlockers drillId={drill.id} blockers={blockers} />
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
      <StopDialog
        drill={drill}
        open={confirm === 'stop'}
        busy={busy === 'stop'}
        onCancel={() => setConfirm(null)}
        onConfirm={async (done) => {
          await stop('stop', done);
          setConfirm(null);
        }}
      />
      <ConfirmDialog
        open={confirm === 'delete'}
        title="Delete this exercise?"
        description={notStarted ? `It is removed from the list.${accounts} This cannot be undone.` : 'It is removed from the list, and so is its report. This cannot be undone.'}
        confirmLabel="Delete"
        destructive
        busy={busy === 'delete'}
        onCancel={() => setConfirm(null)}
        onConfirm={async () => {
          await run('delete', 'Exercise deleted', async () => {
            await drillsApi.remove(drill.id);
            onRemoved();
          });
          setConfirm(null);
        }}
      />
    </div>
  );
}
