import { useState, type ReactNode } from 'react';
import { Button } from '@/components/ui/button';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import { lastSignIn } from '../teams/api';
import { NewPassword, ROW_BUTTON } from './NewPassword';

interface Props {
  userId: number;
  username: string;
  lastLoginAt: string | null | undefined;
  /** The exercise is over: the list is a record, nothing can be changed. */
  editable: boolean;
  live: boolean;
  busy: boolean;
  badge?: ReactNode;
  /** Under the name, for example the positions in a team. */
  detail?: ReactNode;
  /** Buttons that only a team has. */
  children?: ReactNode;
  onRemove: () => void;
}

/** One enrolled player: who, when they last signed in, and what an operator can do for them. */
export function PlayerRow({ userId, username, lastLoginAt, editable, live, busy, badge, detail, children, onRemove }: Props) {
  const [removing, setRemoving] = useState(false);
  return (
    <li className="py-2">
      <div className="flex flex-wrap items-baseline gap-x-2">
        <b className="min-w-0 break-all font-medium">{username}</b>
        {badge}
        <span className="text-xs text-muted-foreground">{lastSignIn(lastLoginAt)}</span>
      </div>
      {detail}
      {editable && (
        <div className="-ml-2 flex flex-wrap">
          {children}
          <NewPassword userId={userId} username={username} disabled={busy} />
          <Button size="sm" variant="ghost" className={ROW_BUTTON} disabled={busy} aria-label={`Remove ${username} from the exercise`} onClick={() => setRemoving(true)}>
            Remove from exercise
          </Button>
        </div>
      )}
      <ConfirmDialog
        open={removing}
        title={`Remove ${username} from this exercise?`}
        description={`${live ? 'The exercise is running, and they lose access to it at once. ' : ''}Their account stays, so you can add them again.`}
        confirmLabel="Remove"
        destructive
        onConfirm={() => {
          setRemoving(false);
          onRemove();
        }}
        onCancel={() => setRemoving(false)}
      />
    </li>
  );
}
