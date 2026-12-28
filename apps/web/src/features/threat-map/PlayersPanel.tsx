import { ChevronDown, ChevronUp } from 'lucide-react';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { cn, formatWhen } from '@/lib/utils';
import { useTeams } from '../competition/api';
import { participantName, usePlayers } from '../teams/api';

const SIDES = ['red', 'blue'] as const;
const SHORT: Intl.DateTimeFormatOptions = { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' };

/** Operators and admins: who is in this exercise, on which side and team, and when each last signed in. */
export function PlayersPanel({ drillId }: { drillId: number }) {
  const players = usePlayers(drillId);
  const teams = useTeams(drillId).data ?? [];
  // Open on a wide screen; on a phone the list waits behind its header so the map keeps its room.
  const [open, setOpen] = useState(() => typeof window === 'undefined' || window.innerWidth >= 768);
  const people = players.data ?? [];
  const signedIn = people.filter((p) => p.last_login_at).length;
  const teamOf = (userId: number) => teams.find((t) => t.members.some((m) => m.user_id === userId))?.name;

  return (
    <section aria-label="Players" className="w-full shrink-0 rounded-lg border border-border bg-card text-sm">
      <button type="button" className="flex w-full items-center justify-between gap-2 px-3 py-2" aria-expanded={open} onClick={() => setOpen((v) => !v)}>
        <span className="font-semibold">Players</span>
        <span className="flex items-center gap-2 text-xs tabular-nums text-muted-foreground">
          {players.data && `${signedIn} of ${people.length} have signed in`}
          {open ? <ChevronDown className="h-4 w-4" /> : <ChevronUp className="h-4 w-4" />}
        </span>
      </button>
      {open && (
        <div className="space-y-2 border-t border-border px-3 py-2">
          {players.isLoading ? (
            <p className="text-muted-foreground">Loading players…</p>
          ) : !players.data ? (
            <p role="alert" className="text-danger">
              The player list could not be loaded.
            </p>
          ) : (
            <div className="max-h-64 space-y-3 overflow-auto">
              {SIDES.map((side) => {
                const members = people.filter((p) => String(p.role).toLowerCase() === side);
                return (
                  <div key={side}>
                    <div className={cn('mb-1 text-xs font-semibold uppercase tracking-wide', side === 'red' ? 'text-danger' : 'text-info')}>
                      {side} · {members.length}
                    </div>
                    {members.length === 0 ? (
                      <p className="text-muted-foreground">No players yet</p>
                    ) : (
                      <ul aria-label={`${side === 'red' ? 'Red' : 'Blue'} players`} className="space-y-1">
                        {members.map((p) => (
                          <li key={p.user_id} className="flex items-baseline justify-between gap-3">
                            <span className="min-w-0 truncate" title={participantName(p)}>
                              {participantName(p)}
                              {teamOf(p.user_id) && <span className="ml-1.5 text-xs text-muted-foreground">{teamOf(p.user_id)}</span>}
                            </span>
                            <span className={cn('shrink-0 text-xs', p.last_login_at ? 'text-success' : 'text-muted-foreground')} title={p.last_login_at ? 'Last signed in' : undefined}>{p.last_login_at ? <><span className="sr-only">signed in </span>{formatWhen(p.last_login_at, SHORT)}</> : 'never signed in'}</span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                );
              })}
            </div>
          )}
          <Link to={`/players?drill=${drillId}`} className="inline-block text-xs font-medium underline-offset-2 hover:underline">
            Manage players
          </Link>
        </div>
      )}
    </section>
  );
}
