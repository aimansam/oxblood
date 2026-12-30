import { Skeleton } from '@/components/ui/skeleton';
import { formatWhen } from '@/lib/utils';
import type { Mission } from './api';
import { useTimeline } from './timeline';

/** The machines' own clock, which is what the logs and the answers use. */
const clock = (at: string) => `${formatWhen(at, { timeStyle: 'medium', timeZone: 'UTC', hourCycle: 'h23' })} UTC`;

/**
 * How the attack really went, shown once play is over: each round's steps in order, the log line that
 * proves them, and what the player's own team answered. The server holds it back until then.
 */
export function Timeline({ mission: m }: { mission: Mission }) {
  const show = m.state === 'ended';
  const query = useTimeline(m.id, show);
  if (!show) return null;
  if (!query.data) return query.isError ? null : <Skeleton className="h-24 w-full" />;
  const { available, rounds } = query.data;
  if (!available || rounds.length === 0) return null;

  return (
    <section aria-label="Attack timeline" className="space-y-4 rounded-lg border border-border bg-card p-4">
      <div>
        <h2 className="font-semibold">Attack timeline</h2>
        <p className="text-sm text-muted-foreground">How the attack really went, in order, with the log line that shows each step.</p>
      </div>
      {rounds.map((r, n) => (
        <div key={n} className="space-y-3">
          {r.round && <h3 className="text-sm font-semibold">{r.round}</h3>}
          <ol className="space-y-3 border-l border-border pl-4">
            {r.steps.map((s, i) => (
              <li key={i} className="relative">
                <span aria-hidden className="absolute -left-[1.3125rem] top-1.5 size-2 rounded-full bg-info" />
                <div className="flex flex-wrap items-baseline justify-between gap-x-3">
                  <span className="min-w-0 break-words font-medium">{s.step}</span>
                  <span className="flex flex-wrap items-baseline gap-x-2 text-sm">
                    {s.value && <b className="font-semibold text-info">{s.value}</b>}
                    {s.at && <span className="tabular-nums text-muted-foreground">{clock(s.at)}</span>}
                  </span>
                </div>
                {s.your_answer != null && (
                  <p className="text-sm">
                    Your answer: <b className="font-semibold">{s.your_answer}</b> <span className={s.correct ? 'text-success' : 'text-danger'}>({s.correct ? 'right' : 'wrong'})</span>
                  </p>
                )}
                {s.evidence && <p className="mt-0.5 whitespace-pre-wrap break-words font-mono text-xs text-muted-foreground">{s.evidence}</p>}
              </li>
            ))}
          </ol>
        </div>
      ))}
    </section>
  );
}
