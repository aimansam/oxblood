import type { Drill } from '@/api/types';
import { drillStatusTone } from '@/components/StatusChip';
import { Select } from '@/components/ui/field';

/** Chooses an exercise by name, number and status. `note` adds a word to an option. */
export function ExerciseSelect({ list, selected, onPick, note }: { list: Drill[]; selected: Drill | undefined; onPick: (id: string) => void; note?: (drill: Drill) => string }) {
  return (
    <Select aria-label="Exercise" className="max-w-md" value={selected?.id ?? ''} onChange={(e) => onPick(e.target.value)}>
      {!selected && <option value="">Choose an exercise…</option>}
      {list.map((d) => (
        <option key={d.id} value={d.id}>
          {d.title} #{d.id} · {drillStatusTone(d.status).label.toLowerCase()}
          {note?.(d)}
        </option>
      ))}
    </Select>
  );
}
