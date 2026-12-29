import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { toast } from 'sonner';
import { errorText } from '@/api/errors';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Select } from '@/components/ui/field';
import { Skeleton } from '@/components/ui/skeleton';
import { cn } from '@/lib/utils';
import { type Candidate, participantName, teamsApi, useRoster } from '../teams/api';
import { PlayerRow } from './PlayerRow';

const SIDES = ['red', 'blue'] as const;

/** An account made for another exercise is deleted with it, so it is marked in the list. */
export const candidateLabel = (c: Candidate) => (c.temporary ? `${c.sub} (temporary, from another exercise)` : c.sub);

/** Red and Blue columns for an exercise without teams: who is enrolled, and adding existing accounts. */
export function SideRoster({ drillId, rosterEditable, live, full }: { drillId: number; rosterEditable: boolean; live: boolean; full: boolean }) {
  const queryClient = useQueryClient();
  const roster = useRoster(drillId);
  const [pick, setPick] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);

  const act = async (fn: () => Promise<unknown>, ok: string) => {
    setBusy(true);
    try {
      await fn();
      toast.success(ok);
    } catch (err) {
      toast.error(errorText(err));
    } finally {
      await Promise.all([queryClient.invalidateQueries({ queryKey: ['roster', drillId] }), queryClient.invalidateQueries({ queryKey: ['range-health', drillId] })]).catch(() => undefined);
      setBusy(false);
    }
  };

  if (roster.isLoading) return <Skeleton className="h-48 w-full" />;
  return (
    <div className="grid gap-4 md:grid-cols-2">
      {SIDES.map((side) => {
        const members = (roster.data?.participants ?? []).filter((p) => String(p.role).toLowerCase() === side);
        const available = (roster.data?.candidates ?? []).filter((c) => String(c.role).toLowerCase() === side);
        return (
          <Card key={side}>
            <CardHeader>
              <CardTitle className={cn(side === 'red' ? 'text-danger' : 'text-info')}>{side === 'red' ? 'Red team' : 'Blue team'}</CardTitle>
              <span className="text-xs text-muted-foreground">
                {members.length} player{members.length === 1 ? '' : 's'}
              </span>
            </CardHeader>
            <CardContent className="space-y-3">
              {members.length === 0 ? (
                <p className="text-muted-foreground">No players yet.</p>
              ) : (
                <ul className="divide-y divide-border">
                  {members.map((p) => (
                    <PlayerRow
                      key={p.user_id}
                      userId={p.user_id}
                      username={participantName(p)}
                      lastLoginAt={p.last_login_at}
                      editable={rosterEditable}
                      live={live}
                      busy={busy}
                      onRemove={() => void act(() => teamsApi.remove(drillId, p.user_id), 'Player removed')}
                    />
                  ))}
                </ul>
              )}
              {rosterEditable && !full && (
                <div className="flex gap-2">
                  <Select aria-label={`Choose ${side} player`} value={pick[side] ?? ''} onChange={(e) => setPick((s) => ({ ...s, [side]: e.target.value }))}>
                    <option value="">{roster.data?.candidatesFailed ? 'Other accounts could not be loaded' : available.length > 0 ? `Add an existing ${side} account…` : `No other ${side} accounts`}</option>
                    {available.map((c) => (
                      <option key={c.id} value={c.id}>
                        {candidateLabel(c)}
                      </option>
                    ))}
                  </Select>
                  <Button
                    variant="outline"
                    disabled={busy || !pick[side]}
                    onClick={() => void act(() => teamsApi.assign(drillId, Number(pick[side]), side), 'Player added').then(() => setPick((s) => ({ ...s, [side]: '' })))}
                  >
                    Add
                  </Button>
                </div>
              )}
            </CardContent>
          </Card>
        );
      })}
    </div>
  );
}
