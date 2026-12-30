import { Skeleton } from '@/components/ui/skeleton';
import type { Mission } from './api';
import { useTimeline } from './timeline';

/**
 * The attack timeline, shown on the mission page once play is over: the order the attack unfolded,
 * built from the findings Blue answered correctly, each with the log line that proves it. The server
 * holds it back until the last round has finished, so it cannot hint at answers during play.
 */
export function Timeline({ mission: m }: { mission: Mission }) {
  const show = m.state === 'ended';
  const query = useTimeline(m.id, show);
  if (!show) return null;
  if (!query.data) return query.isError ? null : <Skeleton className="h-24 w-full" />;
  const { available, steps } = query.data;
  if (!available || steps.length === 0) return null;

  return (
    <section aria-label="Attack timeline" className="space-y-3 rounded-lg border border-border bg-card p-4">
      <div>
        <h2 className="font-semibold">Attack timeline</h2>
        <p className="text-sm text-muted-foreground">How the attack unfolded, in order, with the evidence for each step.</p>
      </div>
      <ol className="space-y-3 border-l border-border pl-4">
        {steps.map((s, i) => (
          <li key={i} className="relative">
            <span aria-hidden className="absolute -left-[1.3125rem] top-1.5 size-2 rounded-full bg-info" />
            <div className="flex flex-wrap items-baseline justify-between gap-x-3">
              <span className="min-w-0 break-words font-medium">{s.step}</span>
              {s.value && <span className="shrink-0 text-sm font-semibold tabular-nums text-info">{s.value}</span>}
            </div>
            {s.evidence && <p className="mt-0.5 whitespace-pre-wrap break-words font-mono text-xs text-muted-foreground">{s.evidence}</p>}
          </li>
        ))}
      </ol>
    </section>
  );
}
