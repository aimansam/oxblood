import { useState } from 'react';
import { errorText } from '@/api/errors';
import { Chip, type Tone } from '@/components/StatusChip';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import type { Mission } from './api';
import { type CheckResult, type Fix, useCheckFix, useFixes } from './fixes';

/**
 * The Blue fixes on the mission page: the repair to make, its points, this team's status, and a
 * "Check my fix" button while the exercise is live and fixing is open. The server runs the check
 * on the range; points stay unless the fix is undone before the round ends.
 */
export function Fixes({ mission: m }: { mission: Mission }) {
  const playing = m.state === 'live' || m.state === 'paused';
  const show = m.side === 'blue' && (playing || m.state === 'ended');
  const query = useFixes(m.id, show);
  if (!show) return null;
  if (!query.data) return query.isError ? null : <Skeleton className="h-24 w-full" />;
  if (query.data.length === 0) return null;

  const open = query.data.some((f) => f.open);
  return (
    <section aria-label="Fixes" className="space-y-3 rounded-lg border border-border bg-card p-4">
      <div>
        <h2 className="font-semibold">Fixes</h2>
        <p className="text-sm text-muted-foreground">
          Repair the range, then check it. {open ? 'Points stay unless the fix is undone before the round ends.' : 'Fixing opens thirty minutes into the round.'}
        </p>
      </div>
      <ul className="space-y-3">
        {query.data.map((f) => (
          <FixItem key={f.id} drillId={m.id} fix={f} live={m.state === 'live'} />
        ))}
      </ul>
    </section>
  );
}

function status(f: Fix): { label: string; tone: Tone } {
  if (f.passed) return { label: 'Fixed', tone: 'success' };
  if (!f.open) return { label: 'Opens later', tone: 'neutral' };
  return { label: 'Not fixed', tone: 'neutral' };
}

function FixItem({ drillId, fix: f, live }: { drillId: number; fix: Fix; live: boolean }) {
  const [note, setNote] = useState<string | null>(null);
  const checkFix = useCheckFix(drillId);
  const { label, tone } = status(f);
  const canCheck = live && f.open && !f.passed;

  const check = () => {
    if (checkFix.isPending) return;
    checkFix.mutate(
      { fixId: f.id },
      {
        onSuccess: (result: CheckResult) => setNote(reply(result)),
        onError: (error) => setNote(errorText(error, 'That check could not be run.')),
      },
    );
  };

  return (
    <li className="space-y-2 rounded-md bg-muted p-3">
      <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
        <span className="min-w-0 break-words font-medium">{f.prompt}</span>
        <span className="flex shrink-0 items-center gap-2">
          <span className="text-xs text-muted-foreground tabular-nums">{f.points} pts</span>
          <Chip label={label} tone={tone} />
        </span>
      </div>
      {f.passed ? (
        f.detail && <p className="text-sm text-muted-foreground">{f.detail}</p>
      ) : canCheck ? (
        <Button type="button" onClick={check} disabled={checkFix.isPending}>
          {checkFix.isPending ? 'Checking…' : 'Check my fix'}
        </Button>
      ) : !f.open ? (
        <p className="text-sm text-muted-foreground">Opens thirty minutes into the round.</p>
      ) : null}
      {note && (
        <p role="status" className="text-sm text-muted-foreground">
          {note}
        </p>
      )}
    </li>
  );
}

function reply(result: CheckResult): string {
  if (!result.ran) return result.detail ?? 'The check could not be run. Try again.';
  if (result.awarded) return `Fixed. +${result.points_earned} points${result.first_blood_bonus ? ` (+${result.first_blood_bonus} first-team bonus)` : ''}.`;
  if (result.passed) return 'Still holding.';
  return result.detail ?? 'Not fixed yet.';
}
