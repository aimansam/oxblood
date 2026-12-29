import { useQueryClient } from '@tanstack/react-query';
import { type FormEvent, useState } from 'react';
import { toast } from 'sonner';
import { errorText } from '@/api/errors';
import { http } from '@/api/http';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';

interface SubmissionResult {
  is_correct: boolean;
  points_earned?: number;
  first_blood?: boolean;
  already_captured?: boolean;
  message?: string | null;
}

/** Player flag submission. The server works out which flag it is. In a pause a typed flag waits. */
export function FlagPanel({ drillId, paused = false }: { drillId: number; paused?: boolean }) {
  const queryClient = useQueryClient();
  const [value, setValue] = useState('');
  const [busy, setBusy] = useState(false);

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
        await Promise.all([['objectives', drillId], ['scoreboard', drillId], ['my-missions']].map((queryKey) => queryClient.invalidateQueries({ queryKey })));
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
    <form
      onSubmit={submit}
      aria-label="Submit a flag"
      className="w-full space-y-2 rounded-lg border border-border bg-card p-2"
    >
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
  );
}
