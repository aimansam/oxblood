import { Copy } from 'lucide-react';
import { useState } from 'react';
import { toast } from 'sonner';
import { errorText } from '@/api/errors';
import { Button } from '@/components/ui/button';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import { Dialog, DialogBody, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { teamsApi } from '../teams/api';
import { newPasswords } from './newPasswords';

/** Several of these stand side by side under a name, so they are quiet and narrow. */
export const ROW_BUTTON = 'px-2 font-medium text-muted-foreground hover:text-foreground';

/** For somebody who forgot their password: a new one, shown once. */
export function NewPassword({ userId, username, disabled }: { userId: number; username: string; disabled?: boolean }) {
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [password, setPassword] = useState<string | null>(null);

  const give = async () => {
    setBusy(true);
    try {
      const made = await teamsApi.newPassword(userId);
      newPasswords.replace(made.username, made.password);
      setPassword(made.password);
      setAsking(false);
    } catch (e) {
      toast.error(errorText(e));
    } finally {
      setBusy(false);
    }
  };
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(`${username}\t${password}`);
      toast.success('Username and password copied');
    } catch {
      toast.error('Copy failed. Select the password and copy it by hand.');
    }
  };

  return (
    <>
      <Button size="sm" variant="ghost" className={ROW_BUTTON} disabled={disabled} aria-label={`New password for ${username}`} onClick={() => setAsking(true)}>
        New password
      </Button>
      <ConfirmDialog
        open={asking}
        title={`New password for ${username}?`}
        description="The current password stops working. You get a new one to hand over, and they choose their own when they sign in. If they are signed in now, that ends."
        confirmLabel="Give a new password"
        busy={busy}
        onConfirm={() => void give()}
        onCancel={() => setAsking(false)}
      />
      <Dialog open={password !== null} onOpenChange={(open) => !open && setPassword(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>New password for {username}</DialogTitle>
            <DialogDescription>It is shown only now. If it gets lost, give another one.</DialogDescription>
          </DialogHeader>
          <DialogBody>
            <p className="select-all rounded-md border border-border bg-muted px-3 py-2 text-center font-mono text-lg">{password}</p>
          </DialogBody>
          <DialogFooter>
            <Button variant="outline" onClick={() => void copy()}>
              <Copy className="h-4 w-4" /> Copy
            </Button>
            <Button onClick={() => setPassword(null)}>Done</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
