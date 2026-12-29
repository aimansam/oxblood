import { useState } from 'react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { formatWhen } from '@/lib/utils';
import { type Round, isFrozen } from './api';

/** A time as a datetime-local field wants it, on the clock of this computer. */
const local = (ms: number) => new Date(ms - new Date(ms).getTimezoneOffset() * 60_000).toISOString().slice(0, 16);

/** From the freeze until the round is finished, players see the scoreboard as it was at that moment. */
export function FreezeRow({ round, now, busy, onSet }: { round: Round; now: number; busy: boolean; onSet: (at: string | null, done: string) => void }) {
  const [value, setValue] = useState('');
  const row = 'flex flex-wrap items-center gap-x-3 gap-y-2 border-t border-border pt-3';
  const at = round.freeze_at ? new Date(round.freeze_at).getTime() : null;

  if (at !== null) {
    const frozen = isFrozen(round, now);
    return (
      <div className={row}>
        <span role="status" className={frozen ? 'font-medium text-info' : 'text-muted-foreground'}>
          {frozen
            ? `Scoreboard frozen: players see the points of ${formatWhen(round.freeze_at)}. You see the live ones.`
            : at > now
              ? `Players stop seeing new points at ${formatWhen(round.freeze_at)}.`
              : `The freeze was planned for ${formatWhen(round.freeze_at)}. That has passed, so the round starts without one.`}
        </span>
        <Button size="sm" variant="outline" disabled={busy} onClick={() => onSet(null, frozen ? 'Players see live points again' : 'Freeze removed')}>
          {frozen ? 'Unfreeze' : 'Remove'}
        </Button>
      </div>
    );
  }

  const past = value !== '' && new Date(value).getTime() <= now;
  return (
    <div className={row}>
      <label className="text-muted-foreground" htmlFor={`freeze-${round.id}`}>
        Freeze the scoreboard for players at
      </label>
      <Input id={`freeze-${round.id}`} type="datetime-local" className="w-56" min={local(now)} value={value} onChange={(e) => setValue(e.target.value)} />
      <Button size="sm" variant="outline" disabled={busy || !value || past} onClick={() => onSet(new Date(value).toISOString(), 'Freeze time set')}>
        Set
      </Button>
      {round.status === 'active' && (
        <Button size="sm" variant="outline" disabled={busy} onClick={() => onSet(new Date(now).toISOString(), 'Scoreboard frozen for players')}>
          Freeze now
        </Button>
      )}
      {past && (
        <span role="alert" className="text-xs text-danger">
          That time has already passed.
        </span>
      )}
    </div>
  );
}
