import type { Drill } from '@/api/types';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';

/** Asks before an exercise is stopped, or cancelled when it has not started. Neither can be undone. */
export function StopDialog({ drill, open, busy, onCancel, onConfirm }: { drill: Drill; open: boolean; busy: boolean; onCancel: () => void; onConfirm: (done: string) => void }) {
  const notStarted = drill.status === 'scheduled';
  const accounts = drill.environment_config?.keep_accounts ? '' : ' Accounts made for it are deleted.';
  return (
    <ConfirmDialog
      open={open}
      title={notStarted ? 'Cancel this exercise for good?' : 'Stop this exercise?'}
      description={
        notStarted
          ? `It moves to the archive and cannot be started later. Its machines are removed.${accounts} To play it another time, duplicate it.`
          : `Players lose access and the machines are removed.${accounts} A stopped exercise cannot be started again.`
      }
      confirmLabel={notStarted ? 'Cancel exercise' : 'Stop exercise'}
      cancelLabel={notStarted ? 'Keep it' : 'Keep it running'}
      destructive
      busy={busy}
      onCancel={onCancel}
      onConfirm={() => onConfirm(notStarted ? 'Exercise cancelled' : 'Exercise stopped')}
    />
  );
}
