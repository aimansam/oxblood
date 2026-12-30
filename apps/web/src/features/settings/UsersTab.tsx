import { useQueryClient } from '@tanstack/react-query';
import { type FormEvent, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { toast } from 'sonner';
import { errorText } from '@/api/errors';
import { useMe } from '@/api/hooks';
import { setToken } from '@/api/token';
import { EmptyState } from '@/components/EmptyState';
import { ErrorNote } from '@/components/ErrorNote';
import { Button } from '@/components/ui/button';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import { Dialog, DialogBody, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Field, Select } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';
import { formatWhen } from '@/lib/utils';
import { MIN_PASSWORD } from '../login/ChangePasswordPage';
import { NewPassword, ROW_BUTTON } from '../players/NewPassword';
import { type Group, ROLE_OPTIONS, type UserRow, adminApi, filterUsers, roleLabel, useUsers } from './api';

type Ask = { what: 'disable' | 'delete'; user: UserRow };

export function UsersTab() {
  const qc = useQueryClient();
  const me = useMe().data?.sub;
  const users = useUsers();
  const [query, setQuery] = useState('');
  const [group, setGroup] = useState<Group>('all');
  const [form, setForm] = useState<UserRow | 'new' | null>(null);
  const [ask, setAsk] = useState<Ask | null>(null);
  const [busy, setBusy] = useState(false);

  if (users.isLoading) return <Skeleton className="h-64 w-full" />;
  if (!users.data) return <ErrorNote title="The users could not be loaded." error={users.error} onRetry={() => void users.refetch()} />;

  // The players page shows the same accounts.
  const refresh = () => Promise.all([qc.invalidateQueries({ queryKey: ['users'] }), qc.invalidateQueries({ queryKey: ['players'] })]);
  const act = async (work: () => Promise<unknown>, done: string) => {
    setBusy(true);
    try {
      await work();
      toast.success(done);
      await refresh();
    } catch (e) {
      toast.error(errorText(e));
    } finally {
      setBusy(false);
      setAsk(null);
    }
  };
  const confirm = ({ what, user }: Ask) =>
    what === 'delete'
      ? act(() => adminApi.deleteUser(user.sub), `${user.sub} deleted`)
      : act(() => adminApi.updateUser(user.sub, { disabled: true }), `${user.sub} can no longer sign in`);

  const all = users.data;
  const rows = filterUsers(all, query, group);
  return (
    <section aria-label="Users">
      {users.isError && <div className="mb-4"><ErrorNote title="Could not refresh, so this may be out of date." error={users.error} onRetry={() => void users.refetch()} /></div>}
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <Input className="max-w-xs" placeholder="Find a user or exercise" aria-label="Find a user" value={query} onChange={(e) => setQuery(e.target.value)} />
        <Select aria-label="Show" className="w-auto" value={group} onChange={(e) => setGroup(e.target.value as Group)}>
          <option value="all">Everyone</option>
          <option value="staff">Admins and operators</option>
          <option value="players">Players</option>
          <option value="temporary">Made for one exercise</option>
        </Select>
        <span className="text-muted-foreground" aria-live="polite">{rows.length === all.length ? `${all.length} user${all.length === 1 ? '' : 's'}` : `${rows.length} of ${all.length} users`}</span>
        <Button className="ml-auto" onClick={() => setForm('new')}>Add user</Button>
      </div>
      {rows.length === 0 ? (
        <EmptyState title="No users match" hint="Try another name or group." />
      ) : (
        <div className="overflow-x-auto rounded-lg border border-border bg-card">
          {/* On a phone every user is a block, so the buttons stay on the screen. */}
          <table className="block w-full text-left sm:table">
            <thead className="hidden border-b border-border text-xs uppercase tracking-wide text-muted-foreground sm:table-header-group">
              <tr>
                <th className="px-4 py-2">User</th>
                <th className="px-4 py-2">Role</th>
                <th className="px-4 py-2">Last sign-in</th>
                <th className="px-4 py-2"><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody className="block divide-y divide-border sm:table-row-group">
              {rows.map((u) => (
                <tr key={u.id} className="flex flex-wrap items-baseline gap-x-3 px-4 py-2.5 sm:table-row">
                  <td className="font-medium [overflow-wrap:anywhere] sm:px-4 sm:py-2.5">
                    {u.sub}
                    {u.sub === me && <span className="ml-2 text-xs font-normal text-muted-foreground">you</span>}
                    {u.disabled && <span className="ml-2 text-xs font-normal text-danger">disabled</span>}
                    {u.temporary_for && <span className="block text-sm font-normal text-muted-foreground">Made for {u.temporary_for}, deleted when it is cleaned up</span>}
                  </td>
                  <td className="whitespace-nowrap sm:px-4 sm:py-2.5">{roleLabel(u.role)}</td>
                  <td className="whitespace-nowrap text-muted-foreground sm:px-4 sm:py-2.5">
                    <span className="sm:hidden">Last sign-in: </span>
                    {u.last_login_at ? formatWhen(u.last_login_at) : 'never'}
                  </td>
                  <td className="-ml-2 flex w-full flex-wrap sm:ml-0 sm:table-cell sm:w-auto sm:whitespace-nowrap sm:py-1.5 sm:pr-2 sm:text-right">
                    <Button size="sm" variant="ghost" className={ROW_BUTTON} aria-label={`Edit ${u.sub}`} onClick={() => setForm(u)}>Edit</Button>
                    {u.sub !== me && (
                      <>
                        {!u.disabled && <NewPassword userId={u.id} username={u.sub} />}
                        {u.disabled ? (
                          <Button size="sm" variant="ghost" className={ROW_BUTTON} disabled={busy} aria-label={`Enable ${u.sub}`} onClick={() => void act(() => adminApi.updateUser(u.sub, { disabled: false }), `${u.sub} can sign in again`)}>Enable</Button>
                        ) : (
                          <Button size="sm" variant="ghost" className={ROW_BUTTON} aria-label={`Disable ${u.sub}`} onClick={() => setAsk({ what: 'disable', user: u })}>Disable</Button>
                        )}
                        <Button size="sm" variant="ghost" className="px-2 text-danger" aria-label={`Delete ${u.sub}`} onClick={() => setAsk({ what: 'delete', user: u })}>Delete</Button>
                      </>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {form && <UserDialog key={form === 'new' ? 'new' : form.id} user={form === 'new' ? null : form} isMe={form !== 'new' && form.sub === me} onClose={() => setForm(null)} onSaved={refresh} />}
      <ConfirmDialog
        open={ask !== null}
        title={ask?.what === 'delete' ? `Delete ${ask.user.sub}?` : `Disable ${ask?.user.sub ?? ''}?`}
        description={
          ask?.what === 'delete'
            ? 'They are signed out and can never sign in again. What they scored stays in the exercises they played. This cannot be undone.'
            : 'They are signed out now and cannot sign in until you enable the account again.'
        }
        confirmLabel={ask?.what === 'delete' ? 'Delete user' : 'Disable user'}
        destructive
        busy={busy}
        onCancel={() => setAsk(null)}
        onConfirm={() => ask && void confirm(ask)}
      />
    </section>
  );
}

/** Add somebody, or change the name and role of somebody. */
function UserDialog({ user, isMe, onClose, onSaved }: { user: UserRow | null; isMe: boolean; onClose: () => void; onSaved: () => Promise<unknown> }) {
  const navigate = useNavigate();
  const [name, setName] = useState(user?.sub ?? '');
  const [password, setPassword] = useState('');
  const [role, setRole] = useState(user?.role ?? 'leader');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const trimmed = name.trim();
  const short = password.length > 0 && password.length < MIN_PASSWORD;
  const changed = !user || trimmed !== user.sub || role !== user.role;
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (user) await adminApi.updateUser(user.sub, { new_sub: trimmed === user.sub ? undefined : trimmed, role: role === user.role ? undefined : role });
      else await adminApi.createUser(trimmed, password, role);
      toast.success(user ? `${trimmed} saved` : `User ${trimmed} created`);
      if (isMe) {
        setToken(null);
        navigate('/login', { replace: true });
        return;
      }
      await onSaved();
      onClose();
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  };

  return (
    <Dialog open onOpenChange={(open) => !open && !busy && onClose()}>
      <DialogContent>
        <form onSubmit={submit} className="flex min-h-0 flex-col">
          <DialogHeader>
            <DialogTitle>{user ? `Edit ${user.sub}` : 'Add user'}</DialogTitle>
            <DialogDescription>{!user ? 'To add many players at once, use the Players page.' : `Saving signs ${isMe ? 'you' : 'them'} out.`}</DialogDescription>
          </DialogHeader>
          <DialogBody className="space-y-3">
            <Field label="Username"><Input value={name} onChange={(e) => setName(e.target.value)} autoComplete="off" autoCapitalize="none" maxLength={64} autoFocus required /></Field>
            {!user && (
              <Field label="Password" error={short ? `Use at least ${MIN_PASSWORD} characters.` : undefined} hint={`At least ${MIN_PASSWORD} characters.`}>
                <Input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" required />
              </Field>
            )}
            <Field label="Role" hint={role === 'admin' ? 'Can do everything, also on this page.' : role === 'leader' ? 'Runs exercises, but cannot change these settings.' : 'Plays exercises.'}>
              <Select value={role} onChange={(e) => setRole(e.target.value)}>
                {ROLE_OPTIONS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </Select>
            </Field>
            {error && <p role="alert" className="text-danger">{error}</p>}
          </DialogBody>
          <DialogFooter>
            <Button type="button" variant="outline" disabled={busy} onClick={onClose}>Cancel</Button>
            <Button type="submit" disabled={busy || !trimmed || !changed || (!user && password.length < MIN_PASSWORD)}>{busy ? 'Saving…' : user ? 'Save' : 'Create user'}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
