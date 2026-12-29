import { type FormEvent, useState } from 'react';
import { errorText } from '@/api/errors';
import { Button } from '@/components/ui/button';
import { type Capture, saveWorkers } from './api';

/** Who worked on a captured flag. It decides whose skill record it goes to, never the points. */
export function WhoWorked({ drillId, capture, cancel, onCancel, onSaved }: { drillId: number; capture: Capture; cancel: string; onCancel: () => void; onSaved: (names: string[]) => void }) {
  const [ticked, setTicked] = useState(() => new Set(capture.members.filter((m) => m.ticked).map((m) => m.user_id)));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const save = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    const chosen = capture.members.filter((m) => ticked.has(m.user_id));
    try {
      await saveWorkers(drillId, capture, chosen.map((m) => m.user_id));
      onSaved(chosen.map((m) => m.name));
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  };
  const toggle = (id: number) =>
    setTicked((before) => {
      const next = new Set(before);
      if (!next.delete(id)) next.add(id);
      return next;
    });

  return (
    <form onSubmit={(e) => void save(e)}>
      <fieldset disabled={busy} className="space-y-2">
        <legend className="font-semibold">Who worked on this?</legend>
        <p className="text-xs text-muted-foreground">It goes into their skill record. Points stay the same.</p>
        <div className="flex flex-wrap gap-x-4 gap-y-1">
          {capture.members.map((m) => (
            <label key={m.user_id} className="flex min-w-0 items-center gap-2 py-1">
              <input type="checkbox" className="shrink-0" checked={ticked.has(m.user_id)} onChange={() => toggle(m.user_id)} />
              <span className="min-w-0 break-all">{m.name}</span>
            </label>
          ))}
        </div>
        {error && (
          <p role="alert" className="text-xs text-danger">
            {error}
          </p>
        )}
        <div className="flex gap-2">
          <Button type="submit" size="sm" disabled={ticked.size === 0}>
            {busy ? 'Saving…' : 'Save'}
          </Button>
          <Button type="button" size="sm" variant="ghost" onClick={onCancel}>
            {cancel}
          </Button>
        </div>
      </fieldset>
    </form>
  );
}
