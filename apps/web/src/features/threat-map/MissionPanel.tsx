import { useQuery } from '@tanstack/react-query';
import { Check, ChevronDown, ChevronUp, Snowflake } from 'lucide-react';
import { useState } from 'react';
import { http } from '@/api/http';
import { cn } from '@/lib/utils';
import { formatSeconds, useNow } from '@/lib/useNow';
import { useMyMissions } from '../mission/api';
import { roundSeconds, useMatchMode, useMyTeam, useScoreboard } from '../competition/api';

interface Objective {
  id: number;
  title: string;
  points: number;
  side: string | null;
  done: boolean;
  flags_captured: number;
  flags_total: number;
}

/** What a player needs while playing: round clock, side and match, freeze notice, objectives. */
export function MissionPanel({ drillId, me, role }: { drillId: number; me: string; role?: string }) {
  const mine = useMyTeam(drillId);
  const board = useScoreboard(drillId);
  const matchMode = useMatchMode(drillId).data;
  const objectives = useQuery({
    queryKey: ['objectives', drillId],
    // Teammates capture flags too, and a new round starts the list again.
    refetchInterval: 15_000,
    queryFn: () => http.get<{ side: string | null; objectives: Objective[] }>(`/api/v2/drills/${drillId}/objectives`),
  });
  // Without teams there is no scoreboard, so the player's own points go here.
  const points = useMyMissions().data?.open.find((m) => m.id === drillId)?.points;
  const now = useNow();
  // Open on a wide screen; on a phone the objectives wait behind the header so the map keeps its room.
  const [open, setOpen] = useState(() => typeof window === 'undefined' || window.innerWidth >= 768);
  const team = mine.data?.team;
  const accountSide = ['red', 'blue'].includes(String(role).toLowerCase()) ? String(role).toLowerCase() : null;
  const side = mine.data?.side ?? objectives.data?.side ?? accountSide;
  const round = mine.data?.round;
  const list = objectives.data?.objectives ?? []; // only the player's own side
  const done = list.filter((o) => o.done).length;
  const captain = team?.members.find((m) => m.user_id === team.captain_user_id)?.sub;

  return (
    <section
      aria-label="Mission"
      className="w-full rounded-lg border border-border bg-card text-sm"
    >
      <button type="button" className="flex w-full items-center justify-between gap-2 px-3 py-2" aria-expanded={open} onClick={() => setOpen((v) => !v)}>
        <span className="flex items-center gap-2 font-semibold">
          {round ? round.name : 'Mission'}
          {side && <span className={cn('text-xs uppercase', side === 'red' ? 'text-danger' : 'text-info')}>{side}</span>}
        </span>
        <span className="flex items-center gap-2 tabular-nums text-muted-foreground">
          {list.length > 0 && <span className="text-xs">{`${done} of ${list.length} done`}</span>}
          {round && <span aria-label="Round time">{formatSeconds(roundSeconds(round, mine.dataUpdatedAt, now))}</span>}
          {open ? <ChevronDown className="h-4 w-4" /> : <ChevronUp className="h-4 w-4" />}
        </span>
      </button>
      {open && (
        <div className="space-y-2 border-t border-border px-3 py-2">
          {team && (
            <p className="text-muted-foreground">
              {team.name}
              {matchMode === 'separate' && <> · Match {team.match_number}</>}
              {!round && ' · waiting for the next round'}
            </p>
          )}
          {points != null && (
            <p>
              Your points: <b className="tabular-nums">{points}</b>
            </p>
          )}
          {board.data?.frozen && (
            <p role="status" className="flex items-center gap-1.5 text-info">
              <Snowflake className="h-3.5 w-3.5" /> Scoreboard frozen
            </p>
          )}
          {side === 'blue' && captain && captain !== me && <p className="text-muted-foreground">Your captain, {captain}, submits Blue answers.</p>}
          {!objectives.data && (
            <p role={objectives.isError ? 'alert' : undefined} className={objectives.isError ? 'text-danger' : 'text-muted-foreground'}>
              {objectives.isError ? 'Your objectives could not be loaded. Trying again.' : 'Loading your objectives…'}
            </p>
          )}
          {objectives.data && list.length === 0 && <p className="text-muted-foreground">This exercise has no objectives for your side.</p>}
          {list.length > 0 && (
            <div>
              <div className="mb-1 text-xs uppercase tracking-wide text-muted-foreground">Objectives</div>
              <ul className="space-y-1">
                {list.map((o) => (
                  <li key={o.id} className="flex items-start gap-2">
                    {o.done ? (
                      <Check role="img" aria-label="Done" className="mt-0.5 h-4 w-4 shrink-0 text-success" />
                    ) : (
                      <span role="img" aria-label="Not done" className="m-0.5 mt-1 h-3 w-3 shrink-0 rounded-full border border-muted-foreground" />
                    )}
                    <span className={cn('flex-1', o.done && 'text-muted-foreground')}>
                      {o.title}
                      {!o.done && o.flags_captured > 0 && <span className="text-xs text-muted-foreground">{` (${o.flags_captured} of ${o.flags_total} flags)`}</span>}
                    </span>
                    {o.points > 0 && <span className="tabular-nums text-muted-foreground">{o.points}</span>}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
