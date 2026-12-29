import { Check, ChevronRight, Clock, Gauge, Network, Server, Target } from 'lucide-react';
import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import type { Scenario } from '@/api/types';
import { Chip, type Tone } from '@/components/StatusChip';
import { cn } from '@/lib/utils';
import { trainsText } from '../skills/words';
import { difficultyLabel, durationLabel, initials, organization, scenarioBrief, scenarioName, summaryStats } from './helpers';

/** One scenario card: identity, brief, and resource counts; selectable in the wizard or linked from Organizations. */
export function ScenarioCard({
  scenario,
  selected = false,
  onSelect,
  href,
  state,
}: {
  scenario: Scenario;
  selected?: boolean;
  onSelect?: () => void;
  href?: string;
  /** Whether it can be played now. */
  state?: { label: string; tone: Tone };
}) {
  const org = organization(scenario);
  const title = scenarioName(scenario);
  const subtitle = title === org ? '' : title;
  const brief = scenarioBrief(scenario);
  const stats = summaryStats(scenario);
  const trains = trainsText(scenario.trains);
  const classes = cn(
    'group flex w-full flex-col gap-3 rounded-xl border p-4 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background',
    href
      ? 'border-border bg-card hover:border-primary/40 hover:bg-muted/30'
      : selected
        ? 'border-primary bg-primary/[0.04] ring-1 ring-primary/20'
        : 'border-border bg-card hover:border-primary/40 hover:bg-muted/30',
  );
  const content = (
    <>
      <span className="flex items-start gap-3">
        <span
          className={cn(
            'flex h-11 w-11 shrink-0 items-center justify-center rounded-xl text-sm font-extrabold tracking-wide ring-1 ring-inset transition-colors',
            selected ? 'bg-primary text-primary-foreground ring-primary' : 'bg-primary/10 text-foreground ring-primary/20',
          )}
        >
          {initials(scenario)}
        </span>
        <span className="min-w-0 flex-1">
          <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className="min-w-0 truncate text-sm font-semibold sm:text-base">{org}</span>
            {state && <Chip {...state} />}
          </span>
          {subtitle && <span className="block truncate text-xs text-muted-foreground">{subtitle}</span>}
          {brief && <span className="mt-1.5 line-clamp-2 text-xs leading-5 text-muted-foreground sm:text-sm">{brief}</span>}
        </span>
        {href ? (
          <span
            aria-hidden
            className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full border border-border bg-background text-muted-foreground transition-colors group-hover:border-primary/50 group-hover:text-foreground"
          >
            <ChevronRight className="h-3.5 w-3.5" />
          </span>
        ) : (
          <span
            aria-hidden
            className={cn(
              'mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full border transition-colors',
              selected ? 'border-primary bg-primary text-primary-foreground' : 'border-border bg-background text-transparent group-hover:border-primary/50',
            )}
          >
            <Check className="h-3 w-3" strokeWidth={3} />
          </span>
        )}
      </span>
      <span className="flex flex-wrap items-center gap-2 border-t border-border/70 pt-3">
        <ScenarioStat icon={<Server className="h-3.5 w-3.5" aria-hidden />} value={stats.machines} label="machines" />
        <ScenarioStat icon={<Network className="h-3.5 w-3.5" aria-hidden />} value={stats.networks} label="networks" />
        <ScenarioStat icon={<Target className="h-3.5 w-3.5" aria-hidden />} value={stats.objectives} label="objectives" />
        {scenario.difficulty && <ScenarioStat icon={<Gauge className="h-3.5 w-3.5" aria-hidden />} value={difficultyLabel(scenario.difficulty)} />}
        {scenario.duration_min && <ScenarioStat icon={<Clock className="h-3.5 w-3.5" aria-hidden />} value={durationLabel(scenario.duration_min)} />}
      </span>
      {trains && <span className="text-xs text-muted-foreground">{trains}</span>}
    </>
  );

  if (href) {
    return (
      <Link to={href} className={classes}>
        {content}
      </Link>
    );
  }
  return (
    <button type="button" role="option" aria-selected={selected} onClick={onSelect} className={classes}>
      {content}
    </button>
  );
}

function ScenarioStat({ icon, value, label }: { icon: ReactNode; value: number | string; label?: string }) {
  return (
    <span className="inline-flex items-center gap-1.5 rounded-md bg-muted/60 px-2 py-1 text-xs text-muted-foreground">
      {icon}
      <span>
        <span className="font-semibold text-foreground">{value}</span> {label}
      </span>
    </span>
  );
}
