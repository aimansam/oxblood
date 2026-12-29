import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { toast } from 'sonner';
import { errorText } from '@/api/errors';
import { http } from '@/api/http';
import { Button } from '@/components/ui/button';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';

export interface FinalRow {
  username: string;
  side: string;
  team: string | null;
  points: number;
}

export const finalRoster = (env: Record<string, unknown>) => (env.final_roster as FinalRow[] | undefined) ?? [];

/** What happens to the accounts made for this exercise once it is over. */
export function AccountsNotice({ drillId, status, env, isAdmin }: { drillId: number; status: string; env: Record<string, unknown>; isAdmin: boolean }) {
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const keep = Boolean(env.keep_accounts);
  const finished = status === 'completed' || status === 'cancelled';
  if (finished && finalRoster(env).length > 0) return null; // done; the results below say so

  const act = async (fn: () => Promise<string>) => {
    setBusy(true);
    try {
      toast.success(await fn());
      await Promise.all(['drills', 'roster', 'teams', 'players'].map((key) => qc.invalidateQueries({ queryKey: [key] })));
    } catch (err) {
      toast.error(errorText(err));
    } finally {
      setBusy(false);
    }
  };
  const deleteNow = async () => {
    const { destroyed } = await http.post<{ destroyed: number }>(`/api/v2/drills/${drillId}/accounts/purge`);
    return destroyed === 0 ? 'There were no accounts to delete' : `${destroyed} account${destroyed === 1 ? '' : 's'} deleted`;
  };

  return (
    <section aria-label="Temporary accounts" className="mt-4 space-y-3 rounded-lg border border-border p-4">
      <label className="flex items-start gap-2 text-sm">
        <input
          type="checkbox"
          className="mt-1"
          checked={!keep}
          disabled={busy}
          onChange={(e) =>
            void act(async () => {
              await http.put(`/api/v2/drills/${drillId}/accounts`, { keep: !e.target.checked });
              return e.target.checked ? 'The accounts will be deleted after cleanup' : 'The accounts will be kept after cleanup';
            })
          }
        />
        <span>
          <b className="font-medium">Delete the accounts made for this exercise</b> when its range is cleaned up
          <span className="block text-xs text-muted-foreground">This covers pasted names and test players. Their results are kept, but they lose their My skills page. Accounts you added from the existing list stay, unless they were made for another exercise.</span>
        </span>
      </label>
      {finished && isAdmin && !keep && (
        <Button size="sm" variant="outline" disabled={busy} onClick={() => setDeleting(true)}>
          Delete the accounts now
        </Button>
      )}
      <ConfirmDialog
        open={deleting}
        title="Delete the accounts made for this exercise?"
        description="These players can no longer sign in, and this cannot be undone. Their results are kept, here and in any other exercise they played."
        confirmLabel="Delete the accounts"
        destructive
        onConfirm={() => {
          setDeleting(false);
          void act(deleteNow);
        }}
        onCancel={() => setDeleting(false)}
      />
    </section>
  );
}

/** Players whose accounts are gone, with the points they ended on. */
export function FinalRoster({ rows }: { rows: FinalRow[] }) {
  const inTeams = rows.some((r) => r.team);
  return (
    <section aria-label="Players whose accounts were deleted" className="mt-4">
      <h2 className="font-semibold">Players whose accounts were deleted</h2>
      <p className="mb-2 text-xs text-muted-foreground">What they scored here is kept.</p>
      <div className="overflow-x-auto rounded-lg border border-border">
        <table className="w-full text-left text-sm">
          <thead className="border-b border-border text-xs uppercase tracking-wide text-muted-foreground">
            <tr>
              <th className="px-4 py-2">Player</th>
              <th className="px-3">Side</th>
              {inTeams && <th className="px-3">Team</th>}
              <th className="px-4 text-right">Points</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {[...rows]
              .sort((a, b) => b.points - a.points)
              .map((r) => (
                <tr key={r.username}>
                  <td className="break-all px-4 py-2 font-medium">{r.username}</td>
                  <td className="px-3 capitalize">{r.side}</td>
                  {inTeams && <td className="px-3">{r.team ?? '—'}</td>}
                  <td className="px-4 text-right tabular-nums">{r.points}</td>
                </tr>
              ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
