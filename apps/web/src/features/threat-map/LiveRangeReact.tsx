import { ArrowLeft, ListChecks, Pause, Play, Square } from 'lucide-react';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { drillsApi } from '@/api/drills';
import type { Drill } from '@/api/types';
import { Chip } from '@/components/StatusChip';
import { Button } from '@/components/ui/button';
import { formatSeconds, useNow } from '@/lib/useNow';
import { cn } from '@/lib/utils';
import { CompetitionBadge } from '../competition/CompetitionBadge';
import { StartBlockers } from '../exercises/StartBlockers';
import { StopDialog } from '../exercises/StopDialog';
import { exerciseState, hasMachines } from '../exercises/state';
import { useLifecycle } from '../exercises/useLifecycle';
import { FlagPanel } from './FlagPanel';
import { MissionPanel } from './MissionPanel';
import { PlayersPanel } from './PlayersPanel';
import { ReadinessDialog } from './ReadinessDialog';
import { FixingControl } from '../competition/FixingControl';
import { RefereeStrip } from './RefereeStrip';
import { readClock } from './clock';
import { ThreatMap } from './map/ThreatMap';
import { useThreatMap } from './useThreatMap';

/** Live range page: header with the exercise controls, the interactive map, and the player / referee panels. */
export function LiveRangeReact({ drill, user }: { drill: Drill; user: { sub: string; role: string } }) {
  const now = useNow();
  const operator = ['admin', 'leader'].includes(String(user.role).toLowerCase());
  const [match, setMatch] = useState(1); // operators: which match's range copy to show
  const [readiness, setReadiness] = useState(false);
  const [stopping, setStopping] = useState(false);
  const map = useThreatMap(drill.id, operator ? match : 1);
  const { actions, blockers, busy, run, start, stop } = useLifecycle(drill);
  const state = exerciseState(drill);
  const playing = drill.status === 'active' || drill.status === 'paused';

  // Machines that were removed are still listed: count them only while the exercise has them.
  const machines = hasMachines(drill) ? (map.data?.assets ?? []) : [];
  const running = machines.filter((a) => String(a.status ?? '').toLowerCase() === 'running').length;
  const failed = machines.some((a) => String(a.status ?? '').toLowerCase() === 'failed' || a.error);
  const networks = map.data?.scenario?.spec?.spec?.networks?.length ?? map.data?.networks?.length ?? 0;
  const clock = readClock(map.data?.clock, map.dataUpdatedAt, now);
  const left = playing && clock?.left != null ? clock.left : null;

  const stats: { label: string; value: string | number; bad?: boolean }[] = [
    { label: 'machines', value: machines.length ? `${running}/${machines.length}` : '--', bad: failed },
    { label: 'networks', value: networks || '--' },
    { label: 'played', value: clock ? formatSeconds(clock.played) : '--:--' },
    ...(left != null ? [{ label: 'time left', value: formatSeconds(left) }] : []),
  ];

  return (
    <div className="fixed inset-0 flex flex-col bg-background text-foreground">
      <header className="flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-border bg-card px-3 py-2 shadow-soft">
        <Link
          to={operator ? `/exercises?drill=${drill.id}` : '/mission'}
          className="grid h-9 w-9 shrink-0 place-items-center rounded-full border border-border bg-card text-foreground transition-colors hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          aria-label={operator ? 'Back to exercises' : 'Back to my mission'}
          title={operator ? 'Back to exercises' : 'Back to my mission'}
        >
          <ArrowLeft className="h-4 w-4" />
        </Link>
        <div className="min-w-0 flex-1">
          <h1 className="truncate text-base font-extrabold tracking-tight">{drill.title || 'Live exercise'}</h1>
          <p className="truncate text-xs text-muted-foreground max-sm:hidden">{operator ? 'Operator view: every machine' : 'Player view: the machines your side may see'}</p>
          <p className={cn('truncate text-xs tabular-nums sm:hidden', failed ? 'text-danger' : 'text-muted-foreground')}>
            {clock ? (left != null ? `${formatSeconds(left)} left` : `${formatSeconds(clock.played)} played`) : state.range}
            {machines.length > 0 && ` · ${running}/${machines.length} machines`}
          </p>
        </div>
        <span role="status" aria-label="Exercise state">
          <Chip label={state.label} tone={state.tone} />
        </span>
        <dl className="hidden items-center gap-2 text-xs sm:flex" aria-label="Range status">
          {stats.map(({ label, value, bad }) => (
            <div key={label} className="flex min-w-[4.5rem] flex-col-reverse rounded-xl bg-muted px-3 py-1 text-right">
              <dt className="text-[10px] font-semibold uppercase text-muted-foreground">{label}</dt>
              <dd className={cn('text-sm font-extrabold tabular-nums', bad && 'text-danger')}>{value}</dd>
            </div>
          ))}
        </dl>
        {operator && (
          <div className="flex flex-wrap items-center gap-2 max-sm:w-full">
            <Button size="sm" variant="secondary" onClick={() => setReadiness(true)}>
              <ListChecks className="h-4 w-4" /> Checks
            </Button>
            {actions.cleanup && (
              <Button size="sm" disabled={busy !== null} onClick={() => stop('cleanup', 'Machines removed')}>
                {busy === 'cleanup' ? 'Cleaning up…' : 'Clean up again'}
              </Button>
            )}
            {actions.prepare && (
              <Button size="sm" disabled={busy !== null} onClick={() => run('prepare', 'Range preparation started', () => drillsApi.prepare(drill.id))}>
                {actions.prepareLabel}
              </Button>
            )}
            {actions.start && (
              <Button size="sm" disabled={busy !== null} onClick={start}>
                Start exercise
              </Button>
            )}
            {actions.pause && (
              <Button size="sm" variant="secondary" disabled={busy !== null} onClick={() => run('pause', 'Exercise paused', () => drillsApi.pause(drill.id))}>
                <Pause className="h-4 w-4" /> Pause
              </Button>
            )}
            {actions.resume && (
              <Button size="sm" disabled={busy !== null} onClick={() => run('resume', 'Exercise resumed', () => drillsApi.resume(drill.id))}>
                <Play className="h-4 w-4" /> Resume
              </Button>
            )}
            {actions.stop && (
              <Button size="sm" variant="outline" disabled={busy !== null} onClick={() => setStopping(true)}>
                {drill.status === 'scheduled' ? (
                  'Cancel exercise'
                ) : (
                  <>
                    <Square className="h-4 w-4" /> Stop
                  </>
                )}
              </Button>
            )}
          </div>
        )}
      </header>

      <main className="min-h-0 flex-1" aria-label="Range map">
        <ThreatMap
          drillId={drill.id}
          operator={operator}
          payload={map.data}
          loading={map.isLoading}
          error={map.error}
          onRetry={() => void map.refetch()}
          dock={
            operator ? (
              <>
                {state.problem && (
                  <p role="alert" className="break-words rounded-lg border border-danger/40 bg-danger/10 p-3 text-sm text-danger">
                    {state.problem}
                  </p>
                )}
                <StartBlockers drillId={drill.id} blockers={blockers} />
                <RefereeStrip drillId={drill.id} match={match} onMatch={setMatch} />
                <FixingControl drillId={drill.id} />
                <PlayersPanel drillId={drill.id} />
              </>
            ) : (
              <>
                <FlagPanel drillId={drill.id} paused={drill.status === 'paused'} />
                <CompetitionBadge drillId={drill.id} className="w-full" />
                <MissionPanel drillId={drill.id} me={user.sub} role={user.role} />
              </>
            )
          }
        />
      </main>

      <ReadinessDialog drillId={drill.id} open={readiness} onOpenChange={setReadiness} />
      <StopDialog
        drill={drill}
        open={stopping}
        busy={busy === 'stop'}
        onCancel={() => setStopping(false)}
        onConfirm={async (done) => {
          await stop('stop', done);
          setStopping(false);
        }}
      />
    </div>
  );
}
