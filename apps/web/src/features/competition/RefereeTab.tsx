import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { toast } from 'sonner';
import { errorText } from '@/api/errors';
import { ErrorNote } from '@/components/ErrorNote';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Field, Select } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';
import { useNow } from '@/lib/useNow';
import { cn, formatWhen } from '@/lib/utils';
import { ScoreboardView } from './ScoreboardView';
import { type Round, type ScoreEvent, type Team, competitionApi, isFrozen, useScoreEvents, useScoreboard } from './api';

const KINDS = [
  ['award', 'Award points'],
  ['penalty', 'Penalty'],
  ['report', 'Report score'],
  ['detection', 'Detection (Blue)'],
] as const;
const LABEL: Record<string, string> = { flag: 'Flag', first_blood: 'First to capture', objective: 'Objective', detection: 'Detection', report: 'Report', award: 'Award', penalty: 'Penalty', undo: 'Undo', answer: 'Answer', fix: 'Fix', service: 'Service down' };
const MAX_POINTS = 10_000;
const FEW = 200;
const ALL = 10_000;

export function RefereeTab({ drillId, teams }: { drillId: number; teams: Team[] }) {
  const qc = useQueryClient();
  const now = useNow(5_000);
  const board = useScoreboard(drillId);
  const [limit, setLimit] = useState(FEW);
  const events = useScoreEvents(drillId, limit);
  const [form, setForm] = useState({ team_id: '', kind: 'award', points: '', reason: '' });
  const [busy, setBusy] = useState(false);

  const points = Number(form.points);
  const wrongPoints = form.points !== '' && !(Number.isInteger(points) && points >= 1 && points <= MAX_POINTS);
  const valid = form.team_id !== '' && form.points !== '' && !wrongPoints && form.reason.trim().length >= 3;
  const act = async (fn: () => Promise<unknown>, ok: string) => {
    setBusy(true);
    try {
      await fn();
      toast.success(ok);
      return true;
    } catch (e) {
      toast.error(errorText(e));
      return false;
    } finally {
      await Promise.all(['scoreboard', 'score-events'].map((k) => qc.invalidateQueries({ queryKey: [k, drillId] })));
      setBusy(false);
    }
  };
  const submit = async () => {
    const saved = await act(
      () => competitionApi.scoreEvent(drillId, { team_id: Number(form.team_id), points, reason: form.reason.trim(), kind: form.kind }),
      form.kind === 'penalty' ? 'Penalty recorded' : 'Points recorded',
    );
    if (saved) setForm((f) => ({ ...f, points: '', reason: '' }));
  };

  const rounds = (board.data?.rounds ?? []) as unknown as Round[];
  const running = rounds.find((r) => r.status === 'active');
  const frozen = !!running && isFrozen(running, now);
  const ledger = events.data?.events ?? [];

  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_22rem]">
      <div className="min-w-0 space-y-4">
        {frozen && (
          <p role="status" className="rounded-md border border-info/40 bg-info/10 px-3 py-2">
            Frozen for players since {formatWhen(running.freeze_at)}. These are the live points; players see them when {running.name} is finished.
          </p>
        )}
        {board.isLoading ? (
          <Skeleton className="h-40 w-full" />
        ) : board.data ? (
          <ScoreboardView board={board.data} />
        ) : (
          <ErrorNote title="The scoreboard could not be loaded." error={board.error} onRetry={() => void board.refetch()} />
        )}
        <Card>
          <CardHeader>
            <CardTitle>Score changes</CardTitle>
          </CardHeader>
          <CardContent>
            {events.isLoading ? (
              <Skeleton className="h-20 w-full" />
            ) : !events.data ? (
              <ErrorNote title="The score changes could not be loaded." error={events.error} onRetry={() => void events.refetch()} />
            ) : ledger.length === 0 ? (
              <p className="text-muted-foreground">No score changes yet.</p>
            ) : (
              <>
                <ul className="divide-y divide-border">
                  {ledger.map((e) => (
                    <LedgerRow
                      key={e.id}
                      event={e}
                      team={teams.find((t) => t.id === e.team_id)?.name ?? 'Unknown team'}
                      round={rounds.find((r) => r.id === e.round_id)?.name}
                      busy={busy}
                      onUndo={() => void act(() => competitionApi.undoScore(drillId, e.id), 'Score change undone')}
                    />
                  ))}
                </ul>
                {events.data.total > ledger.length && (
                  <p className="mt-3 flex flex-wrap items-center gap-3 border-t border-border pt-3 text-muted-foreground">
                    The latest {ledger.length} of {events.data.total} changes.
                    {limit === FEW && (
                      <Button size="sm" variant="outline" onClick={() => setLimit(ALL)}>
                        Show all
                      </Button>
                    )}
                  </p>
                )}
              </>
            )}
          </CardContent>
        </Card>
      </div>
      <Card className="h-fit">
        <CardHeader>
          <CardTitle>Give or take points</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          <Field label="Team">
            <Select aria-label="Team" value={form.team_id} onChange={(e) => setForm({ ...form, team_id: e.target.value })}>
              <option value="">Choose a team…</option>
              {teams.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Type">
            <Select aria-label="Type" value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })}>
              {KINDS.map(([v, l]) => (
                <option key={v} value={v}>
                  {l}
                </option>
              ))}
            </Select>
          </Field>
          <Field
            label="Points"
            error={wrongPoints ? (points < 0 && form.kind !== 'penalty' ? 'To take points away, choose Penalty.' : `Enter a whole number from 1 to ${MAX_POINTS.toLocaleString()}.`) : undefined}
            hint={form.kind === 'penalty' ? 'These points are taken away.' : undefined}
          >
            <Input aria-label="Points" type="number" min={1} max={MAX_POINTS} value={form.points} onChange={(e) => setForm({ ...form, points: e.target.value })} />
          </Field>
          <Field label="Reason" hint="Required. Kept with your name in the score changes.">
            <Input aria-label="Reason" maxLength={500} value={form.reason} onChange={(e) => setForm({ ...form, reason: e.target.value })} />
          </Field>
          {board.data && !running && <p className="text-xs text-muted-foreground">No round is running, so these points go in the “Other” column.</p>}
          <Button className="w-full" disabled={busy || !valid} onClick={() => void submit()}>
            Record
          </Button>
        </CardContent>
      </Card>
    </div>
  );
}

function LedgerRow({ event: e, team, round, busy, onUndo }: { event: ScoreEvent; team: string; round?: string; busy: boolean; onUndo: () => void }) {
  return (
    <li className="flex items-start justify-between gap-4 py-2">
      <div className="min-w-0">
        <b className="font-medium">{team}</b>{' '}
        <span className="text-muted-foreground">
          · {LABEL[e.kind] ?? e.kind}
          {e.player && ` · ${e.player}`}
          {e.undone && ' · undone'}
        </span>
        {e.reason && <span className="block break-words text-xs">{e.reason}</span>}
        <span className="block text-xs text-muted-foreground">{[round ?? 'Outside a round', e.created_by && !e.created_by.startsWith('system:') && `by ${e.created_by}`, formatWhen(e.created_at)].filter(Boolean).join(' · ')}</span>
      </div>
      <div className="flex shrink-0 items-center gap-2">
        {e.can_undo && (
          <Button size="sm" variant="ghost" className="px-2 font-medium text-muted-foreground hover:text-foreground" disabled={busy} aria-label={`Undo ${e.reason} for ${team}`} onClick={onUndo}>
            Undo
          </Button>
        )}
        <b className={cn('min-w-12 text-right tabular-nums', e.undone ? 'text-muted-foreground line-through' : e.points < 0 ? 'text-danger' : e.points > 0 ? 'text-success' : 'text-muted-foreground')}>
          {e.points > 0 ? '+' : ''}
          {e.points}
        </b>
      </div>
    </li>
  );
}
