import { Select } from '@/components/ui/field';
import type { Position } from './api';
import { choicesFor, chosenFor, withChoice } from './words';

const SIDES = [
  { side: 'red', label: 'Red' },
  { side: 'blue', label: 'Blue' },
] as const;

/** A player's position for each side. Once the exercise is over it is only read. */
export function Positions({ name, captain, held, positions, editable, busy, onChange }: { name: string; captain: boolean; held: string[]; positions: Position[]; editable: boolean; busy: boolean; onChange: (held: string[]) => void }) {
  if (!editable) {
    const names = positions.filter((p) => held.includes(p.id) || (p.captain && captain)).map((p) => p.name);
    return names.length > 0 ? <p className="text-xs text-muted-foreground">{names.join(', ')}</p> : null;
  }
  return (
    <div className="flex flex-wrap gap-x-3 gap-y-1 py-1">
      {SIDES.map(({ side, label }) => (
        <label key={side} className="flex items-center gap-1.5 text-xs text-muted-foreground">
          {label}
          <Select
            className="h-8 w-44 px-2 text-xs text-foreground"
            aria-label={`${label} position of ${name}`}
            value={chosenFor(positions, side, held)}
            disabled={busy}
            onChange={(e) => onChange(withChoice(positions, side, held, e.target.value))}
          >
            {choicesFor(positions, side, captain).map((c) => (
              <option key={c.value} value={c.value}>
                {c.label}
              </option>
            ))}
          </Select>
        </label>
      ))}
    </div>
  );
}
