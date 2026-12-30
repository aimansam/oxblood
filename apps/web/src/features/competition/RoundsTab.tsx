import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { toast } from 'sonner';
import { errorText } from '@/api/errors';
import type { Drill } from '@/api/types';
import { ErrorNote } from '@/components/ErrorNote';
import { Chip } from '@/components/StatusChip';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import { Select } from '@/components/ui/field';
import { Skeleton } from '@/components/ui/skeleton';
import { formatSeconds, useNow } from '@/lib/useNow';
import { formatWhen } from '@/lib/utils';
import { FixingControl } from './FixingControl';
import { FreezeRow } from './FreezeRow';
import { type FlagRotation, type RangeReset, type Round, type Team, competitionApi, describeAssignments, isFrozen, roundSeconds, useFlagRotation, useRangeReset, useRounds } from './api';

const LINK = 'font-medium underline underline-offset-2';
const PLANS = [
  [1, '1 round, no swap'],
  [2, '2 rounds'],
  [4, '4 rounds'],
  [6, '6 rounds'],
] as const;

/** What did not get onto the machines, and whether it can still be scored. Null when all went well. */
export function flagTrouble(rotation: FlagRotation | null | undefined): string | null {
  if (!rotation || (rotation.status !== 'partial' && rotation.status !== 'failed')) return null;
  const lost = rotation.lost ?? [];
  const kept = rotation.failed.map((f) => f.flag).filter((f) => !lost.includes(f));
  if (lost.length + kept.length === 0) return 'The new flags could not be put on the machines.';
  return [
    lost.length > 0 && `Nobody can score ${lost.join(', ')} until ${lost.length === 1 ? 'it is' : 'they are'} planted again.`,
    kept.length > 0 && `Still scored with the old value: ${kept.join(', ')}.`,
  ]
    .filter(Boolean)
    .join(' ');
}

function tellAboutFlags(rotation: FlagRotation | undefined, asked: boolean) {
  const trouble = flagTrouble(rotation);
  if (trouble) toast.warning(`${trouble} Use “Re-plant flags” to try again.`);
  else if (asked && rotation?.status === 'skipped') toast.info(rotation.detail ?? 'There are no flags to plant.');
  else if (asked) toast.success('Flags planted again');
}

export function RoundsTab({ drill, teams }: { drill: Drill; teams: Team[] }) {
  const drillId = drill.id;
  const qc = useQueryClient();
  const rounds = useRounds(drillId);
  const reset = useRangeReset(drillId).data;
  const rotation = useFlagRotation(drillId).data;
  const now = useNow();
  const [busy, setBusy] = useState<string | null>(null);
  const [asking, setAsking] = useState<'finish' | 'reset' | null>(null);

  /** One change at a time; `key` names the button that is working. */
  const act = async (key: string, fn: () => Promise<unknown>, ok?: string) => {
    setBusy(key);
    try {
      await fn();
      if (ok) toast.success(ok);
    } catch (e) {
      toast.error(errorText(e));
    } finally {
      // Also after a failure: the page may be behind what another referee did.
      await Promise.all(['rounds', 'scoreboard', 'my-team', 'timeline'].map((k) => qc.invalidateQueries({ queryKey: [k, drillId] })));
      setBusy(null);
    }
  };

  if (rounds.isLoading) return <Skeleton className="h-40 w-full" />;
  if (!rounds.data) return <ErrorNote title="The rounds could not be loaded." error={rounds.error} onRetry={() => void rounds.refetch()} />;

  const list = rounds.data;
  const status = String(drill.status);
  const over = status === 'completed' || status === 'cancelled';
  const running = list.find((r) => r.status === 'active');
  const next = running ? undefined : list.find((r) => r.status === 'pending');
  const untouched = list.every((r) => r.status === 'pending');
  const prepared = Boolean((drill.environment_config as Record<string, unknown> | null | undefined)?.provision_run_id);
  const rangeReady = reset?.status !== 'resetting' && reset?.status !== 'failed';
  const empty = teams.filter((t) => t.member_count === 0).map((t) => t.name);
  const trouble = running && rotation?.round === running.number ? flagTrouble(rotation) : null;
  const plan = (n: number) => act('plan', () => competitionApi.planRounds(drillId, n), n === 1 ? 'One round planned' : `${n} rounds planned`);

  return (
    <div className="space-y-4">
      {over && <p className="text-muted-foreground">This exercise is over, so its rounds can no longer be changed.</p>}
      {status === 'scheduled' && list.length > 0 && (
        <p className="text-muted-foreground">
          Round 1 can start once the exercise is running.{' '}
          <Link className={LINK} to={`/exercises?drill=${drillId}`}>
            Open the exercise
          </Link>
        </p>
      )}
      {status === 'paused' && (
        <p role="status" className="text-muted-foreground">
          The exercise is paused: nothing scores{running ? ' and the round clock stands still' : ', and a round can start only after it resumes'}.{' '}
          <Link className={LINK} to={`/live/${drillId}`}>
            Open the live range
          </Link>
        </p>
      )}
      {!over && empty.length > 0 && list.some((r) => r.status !== 'finished') && (
        <p role="status" className="rounded-md border border-warning bg-warning/10 px-3 py-2">
          {empty.join(', ')} {empty.length === 1 ? 'has' : 'have'} no players.{' '}
          <Link className={LINK} to={`/players?drill=${drillId}`}>
            Add players
          </Link>
        </p>
      )}
      {trouble && (
        <p role="alert" className="rounded-md border border-warning bg-warning/10 px-3 py-2">
          <b className="font-semibold">Some flags are not on the machines.</b> {trouble} Press “Re-plant flags” to try again.
        </p>
      )}

      {running && <FixingControl drillId={drillId} />}

      {!over && untouched && (
        <Card>
          <CardContent className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <div className="font-semibold">{list.length === 0 ? 'Plan the rounds' : 'Number of rounds'}</div>
              <p className="text-muted-foreground">
                Teams swap sides after every round, and the points of all rounds are added up.
                {list.some((r) => r.freeze_at) && ' Changing this removes the freeze times.'}
              </p>
            </div>
            {list.length === 0 ? (
              <Button disabled={busy !== null} onClick={() => void plan(2)}>
                Plan 2 rounds
              </Button>
            ) : (
              <Select aria-label="Number of rounds" className="w-48" disabled={busy !== null} value={list.length} onChange={(e) => void plan(Number(e.target.value))}>
                {!PLANS.some(([n]) => n === list.length) && <option value={list.length}>{list.length} rounds</option>}
                {PLANS.map(([n, label]) => (
                  <option key={n} value={n}>
                    {label}
                  </option>
                ))}
              </Select>
            )}
          </CardContent>
        </Card>
      )}

      {list.length > 0 && (
        <ul className="space-y-3">
          {list.map((r) => {
            const sides = describeAssignments(r, teams);
            return (
              <li key={r.id}>
                <Card>
                  <CardContent className="space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-3">
                      <div>
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-base font-semibold">{r.name}</span>
                          <RoundChip round={r} next={r.id === next?.id} paused={status === 'paused'} over={over} />
                          {r.played_seconds != null && (
                            <span className="tabular-nums text-muted-foreground" aria-label={r.status === 'active' ? 'Round time' : 'Time played'}>
                              {formatSeconds(roundSeconds(r, rounds.dataUpdatedAt, now))}
                            </span>
                          )}
                        </div>
                        <div className="text-muted-foreground">
                          <span className="text-danger">Red:</span> {sides.red.join(', ') || '—'} · <span className="text-info">Blue:</span> {sides.blue.join(', ') || '—'}
                        </div>
                      </div>
                      <div className="flex flex-wrap items-center gap-3">
                        {r.id === next?.id && status === 'active' && rangeReady && (
                          <Button
                            size="sm"
                            disabled={busy !== null}
                            onClick={() =>
                              void act('start', async () => {
                                const started = await competitionApi.startRound(drillId, r.number);
                                toast.success(`${r.name} started`);
                                tellAboutFlags(started.flag_rotation, false);
                              })
                            }
                          >
                            {busy === 'start' ? 'Starting…' : 'Start round'}
                          </Button>
                        )}
                        {r.status === 'active' && !over && (
                          <>
                            {prepared && (
                              <Button size="sm" variant="outline" disabled={busy !== null} onClick={() => void act('flags', async () => tellAboutFlags(await competitionApi.rotateFlags(drillId, r.number), true))}>
                                {busy === 'flags' ? 'Planting…' : 'Re-plant flags'}
                              </Button>
                            )}
                            <Button size="sm" variant="outline" disabled={busy !== null} onClick={() => setAsking('finish')}>
                              Finish round
                            </Button>
                          </>
                        )}
                      </div>
                    </div>
                    {r.status !== 'finished' && !over && <FreezeRow key={r.freeze_at ?? ''} round={r} now={now} busy={busy !== null} onSet={(at, done) => void act('freeze', () => competitionApi.freeze(drillId, r.number, at), done)} />}
                  </CardContent>
                </Card>
              </li>
            );
          })}
        </ul>
      )}

      {prepared && !over && list.length > 0 && (
        <Card>
          <CardContent className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <div className="font-semibold">Range</div>
              <p className="text-muted-foreground" aria-live="polite">
                {resetText(reset)}
                {running && ' Finish the round first.'}
              </p>
            </div>
            <Button variant="outline" disabled={busy !== null || !!running || reset?.status === 'resetting'} onClick={() => setAsking('reset')}>
              Reset range
            </Button>
          </CardContent>
        </Card>
      )}

      <ConfirmDialog
        open={asking === 'finish' && !!running}
        title={`Finish ${running?.name ?? 'the round'}?`}
        description={`Teams stop scoring, and it cannot be started again.${running && isFrozen(running, now) ? ' Players then see the final points of the round.' : ''}`}
        confirmLabel="Finish round"
        onConfirm={() => {
          setAsking(null);
          if (running) void act('finish', () => competitionApi.finishRound(drillId, running.number), `${running.name} finished`);
        }}
        onCancel={() => setAsking(null)}
      />
      <ConfirmDialog
        open={asking === 'reset'}
        title="Reset the range?"
        description="Every machine goes back to its clean state and restarts. Everything the players changed on them is lost. This takes a few minutes, and the next round waits for it."
        confirmLabel="Reset range"
        destructive
        onConfirm={() => {
          setAsking(null);
          void act('reset', () => competitionApi.resetRange(drillId), 'Range reset started');
        }}
        onCancel={() => setAsking(null)}
      />
    </div>
  );
}

function RoundChip({ round, next, paused, over }: { round: Round; next: boolean; paused: boolean; over: boolean }) {
  if (round.status === 'active' && !over) return paused ? <Chip label="Paused" tone="info" /> : <Chip label="Running" tone="success" />;
  if (round.status === 'pending') return <Chip label={over ? 'Not played' : next ? 'Next' : 'Later'} tone="neutral" />;
  return <Chip label="Finished" tone="neutral" />;
}

function resetText(reset: RangeReset | null | undefined): string {
  switch (reset?.status) {
    case 'resetting':
      return 'Putting every machine back to its clean state. The next round can start when this is done.';
    case 'failed':
      return `The last reset failed: ${(reset.error ?? 'unknown error').replace(/\.$/, '')}. Reset again before the next round.`;
    case 'ready':
      return `Last reset ${formatWhen(reset.at)}. The machines are running.`;
    default:
      return 'Put every machine back to its clean state between rounds, so the next teams start fresh.';
  }
}
