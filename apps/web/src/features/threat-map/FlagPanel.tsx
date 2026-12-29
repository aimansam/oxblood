import { useQueryClient } from '@tanstack/react-query';
import { type FormEvent, useState } from 'react';
import { toast } from 'sonner';
import { errorText } from '@/api/errors';
import { http } from '@/api/http';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Practised } from '../skills/Practised';
import type { Learned } from '../skills/api';

interface SubmissionResult {
  is_correct: boolean;
  points_earned?: number;
  first_blood?: boolean;
  already_captured?: boolean;
  message?: string | null;
  /** Null when the flag adds nothing to the skill record. */
  learned?: Learned | null;
}

/** Player flag submission. The server works out which flag it is. In a pause a typed flag waits. */
export function FlagPanel({ drillId, paused = false }: { drillId: number; paused?: boolean }) {
  const queryClient = useQueryClient();
  const [value, setValue] = useState('');
  const [busy, setBusy] = useState(false);
  // Every correct flag asks for itself, so a quick second one does not take the first question away.
  const [learned, setLearned] = useState<{ id: number; learned: Learned }[]>([]);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const flag = value.trim();
    if (!flag) return toast.error('Please enter a flag');
    setBusy(true);
    try {
      const result = await http.post<SubmissionResult>('/api/v2/submissions?user_id=0', {
        drill_id: drillId,
        lab_flag_id: 0, // resolved server-side from the drill's objectives
        flag_value: flag,
        hints_used: 0,
      });
      if (result.already_captured) {
        toast.info(result.message ?? 'Flag already captured');
      } else if (result.is_correct) {
        toast.success(result.first_blood ? `First blood! +${result.points_earned ?? 0} pts` : `Correct! +${result.points_earned ?? 0} pts`);
        const got = result.learned;
        if (got) setLearned((before) => [{ id: Date.now(), learned: got }, ...before]);
        await Promise.all([['objectives', drillId], ['scoreboard', drillId], ['my-missions'], ['skills']].map((queryKey) => queryClient.invalidateQueries({ queryKey })));
      } else {
        toast.error(result.message ?? 'Incorrect flag');
      }
      setValue('');
    } catch (err) {
      toast.error(errorText(err, 'The flag could not be sent. Try again.'));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="w-full space-y-2 rounded-lg border border-border bg-card p-2">
      <form onSubmit={submit} aria-label="Submit a flag" className="space-y-2">
        {paused && (
          <p role="status" className="px-1 text-xs">
            <b>The exercise is paused.</b> The clock has stopped and flags count again once it resumes.
          </p>
        )}
        <div className="flex items-center gap-2">
          <Input value={value} onChange={(e) => setValue(e.target.value)} placeholder="Submit a flag" aria-label="Flag" autoComplete="off" spellCheck={false} />
          <Button type="submit" size="sm" disabled={busy || paused || !value.trim()}>
            {busy ? 'Checking…' : 'Submit'}
          </Button>
        </div>
      </form>
      {learned.map((item) => (
        <Practised key={item.id} drillId={drillId} learned={item.learned} onDone={() => setLearned((before) => before.filter((i) => i !== item))} />
      ))}
    </div>
  );
}
