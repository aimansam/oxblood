import { useState } from 'react';
import { Button } from '@/components/ui/button';
import { WhoWorked } from './WhoWorked';
import type { Capture, Learned } from './api';

/** Under the flag box after a correct flag: what it practised, and for a team who worked on it. */
export function Practised({ drillId, learned, onDone }: { drillId: number; learned: Learned; onDone: () => void }) {
  const [saved, setSaved] = useState<string[] | null>(null);
  const { ask, skills } = learned;
  // Opened again, it starts from what was saved.
  const capture: Capture | undefined = ask && saved ? { ...ask, members: ask.members.map((m) => ({ ...m, ticked: saved.includes(m.name) })) } : ask;
  const [editing, setEditing] = useState(true);

  return (
    <section aria-label="What you practised" className="space-y-2 border-t border-border px-1 pt-2 text-sm">
      {skills.length > 0 && (
        <p role="status">
          You practised: <b className="font-semibold">{skills.join(', ')}</b>
        </p>
      )}
      {capture && editing ? (
        <WhoWorked
          drillId={drillId}
          capture={capture}
          cancel={saved ? 'Cancel' : 'Skip'}
          onCancel={saved ? () => setEditing(false) : onDone}
          onSaved={(names) => {
            setSaved(names);
            setEditing(false);
          }}
        />
      ) : (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="min-w-0 break-words text-xs text-muted-foreground">{saved && `Worked on by ${saved.join(', ')}.`}</span>
          <span className="flex gap-1">
            {capture && (
              <Button size="sm" variant="ghost" onClick={() => setEditing(true)}>
                Change
              </Button>
            )}
            <Button size="sm" variant="ghost" onClick={onDone}>
              Close
            </Button>
          </span>
        </div>
      )}
    </section>
  );
}
