import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { toast } from 'sonner';
import { useDrills } from '@/api/hooks';
import type { Drill } from '@/api/types';
import { errorText } from '@/api/errors';
import { EmptyState } from '@/components/EmptyState';
import { ErrorNote } from '@/components/ErrorNote';
import { Chip, type Tone } from '@/components/StatusChip';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Field, Select, Textarea } from '@/components/ui/field';
import { Skeleton } from '@/components/ui/skeleton';
import { formatWhen } from '@/lib/utils';
import { type RefReport, competitionApi, useReports } from './api';

const SCORES = [0, 10, 20];

/** The report switch of an exercise; undefined when its scenario has no Blue work to report on. */
export const reportSwitch = (drill: Drill | undefined) => (drill?.environment_config as { blue_report?: { enabled?: boolean } } | null | undefined)?.blue_report;

function statusChip(status: string): { label: string; tone: Tone } {
  if (status === 'marked') return { label: 'Marked', tone: 'success' };
  if (status === 'submitted') return { label: 'Waiting to mark', tone: 'info' };
  return { label: 'Draft', tone: 'neutral' };
}

/** The operator's report screen: switch it on or off before the start, read each Blue team's report and mark it. */
export function ReportsTab({ drillId }: { drillId: number }) {
  const qc = useQueryClient();
  const drills = useDrills();
  const reports = useReports(drillId);
  const [busy, setBusy] = useState(false);
  const drill = drills.data?.find((d) => d.id === drillId);
  const enabled = !!reportSwitch(drill)?.enabled;
  const early = drill?.status === 'scheduled';

  const toggle = async () => {
    setBusy(true);
    try {
      await competitionApi.enableReport(drillId, !enabled);
      toast.success(enabled ? 'Incident report switched off' : 'Incident report switched on');
      await qc.invalidateQueries({ queryKey: ['drills'] });
    } catch (e) {
      toast.error(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  if (drill && !reportSwitch(drill)) return <EmptyState title="No incident report" hint="This scenario has no investigation for Blue to report on." />;

  return (
    <div className="space-y-4">
      <Card>
        <CardContent className="flex flex-wrap items-center justify-between gap-3">
          <div className="min-w-0">
            <h2 className="font-semibold">Incident report</h2>
            <p className="text-sm text-muted-foreground">
              {enabled ? 'On for this exercise. Each Blue team writes one per round, worth up to 100 points.' : 'Off for this exercise. The questions are worth 100 points more instead.'}
              {!early && ' It can only be switched before the start.'}
            </p>
          </div>
          {early && (
            <Button variant={enabled ? 'outline' : 'primary'} disabled={busy} onClick={() => void toggle()}>
              {enabled ? 'Switch off' : 'Switch on'}
            </Button>
          )}
        </CardContent>
      </Card>

      {!enabled ? null : reports.isLoading ? (
        <Skeleton className="h-40 w-full" />
      ) : !reports.data ? (
        <ErrorNote title="The reports could not be loaded." error={reports.error} onRetry={() => void reports.refetch()} />
      ) : reports.data.length === 0 ? (
        <EmptyState title="No reports yet" hint="A team's report appears here once they start writing it." />
      ) : (
        reports.data.map((r) => <ReportCard key={r.id} drillId={drillId} report={r} onMarked={() => void reports.refetch()} />)
      )}
    </div>
  );
}

function ReportCard({ drillId, report, onMarked }: { drillId: number; report: RefReport; onMarked: () => void }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(report.status === 'submitted');
  const [marks, setMarks] = useState<Record<string, { score: number | null; reason: string }>>(() =>
    Object.fromEntries(report.parts.map((p) => [p.key, { score: report.marks[p.key]?.score ?? null, reason: report.marks[p.key]?.reason ?? '' }])),
  );
  const [busy, setBusy] = useState(false);
  const { label, tone } = statusChip(report.status);
  const canMark = report.can_mark;
  const total = report.parts.reduce((sum, p) => sum + (marks[p.key]?.score ?? 0), 0);

  const complete = report.parts.every((p) => marks[p.key]?.score != null);

  const save = async () => {
    setBusy(true);
    try {
      await competitionApi.markReport(
        drillId,
        report.id,
        Object.fromEntries(report.parts.map((p) => [p.key, { score: marks[p.key]?.score ?? 0, reason: marks[p.key]?.reason ?? '' }])),
      );
      toast.success(`Report marked: ${total} / 100`);
      await Promise.all(['scoreboard', 'score-events'].map((k) => qc.invalidateQueries({ queryKey: [k, drillId] })));
      onMarked();
    } catch (e) {
      toast.error(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card>
      <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-x-3 gap-y-1 space-y-0">
        <CardTitle className="min-w-0 break-words">{[report.team ?? 'Blue', report.round].filter(Boolean).join(' · ')}</CardTitle>
        <div className="flex shrink-0 items-center gap-2">
          {report.status === 'marked' && <span className="text-sm text-muted-foreground tabular-nums">{report.points} / 100</span>}
          <Chip label={label} tone={tone} />
          <Button size="sm" variant="ghost" onClick={() => setOpen((o) => !o)}>
            {open ? 'Hide' : 'Open'}
          </Button>
        </div>
      </CardHeader>
      {open && (
        <CardContent className="space-y-4">
          {report.submitted_at && <p className="text-xs text-muted-foreground">Sent in {formatWhen(report.submitted_at)}</p>}
          {report.parts.map((part) => (
            <div key={part.key} className="space-y-1 border-t border-border pt-3 first:border-0 first:pt-0">
              <div className="flex flex-wrap items-baseline justify-between gap-x-3">
                <span className="font-medium">{part.title}</span>
                <span className="text-xs text-muted-foreground">{part.help}</span>
              </div>
              <p className="whitespace-pre-wrap break-words rounded-md bg-muted p-3 text-sm">
                {report.answers[part.key] || <span className="text-muted-foreground">Left blank.</span>}
              </p>
              {canMark && (
                <div className="flex flex-wrap items-end gap-2">
                  <Field label="Mark" className="w-28">
                    <Select
                      aria-label={`Mark for ${part.title}`}
                      value={marks[part.key]?.score ?? ''}
                      onChange={(e) => setMarks((m) => ({ ...m, [part.key]: { ...m[part.key], score: Number(e.target.value) } }))}
                    >
                      <option value="" disabled>
                        Choose
                      </option>
                      {SCORES.map((s) => (
                        <option key={s} value={s}>
                          {s}
                        </option>
                      ))}
                    </Select>
                  </Field>
                  <Field label="Reason" className="min-w-0 flex-1">
                    <Textarea
                      aria-label={`Reason for ${part.title}`}
                      className="min-h-[44px]"
                      maxLength={500}
                      value={marks[part.key]?.reason ?? ''}
                      onChange={(e) => setMarks((m) => ({ ...m, [part.key]: { ...m[part.key], reason: e.target.value } }))}
                    />
                  </Field>
                </div>
              )}
            </div>
          ))}
          {canMark ? (
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border pt-3">
              <span className="font-semibold tabular-nums">Total: {total} / 100</span>
              <Button disabled={busy || !complete} onClick={() => void save()}>
                {busy ? 'Saving…' : report.status === 'marked' ? 'Save marks again' : 'Save marks'}
              </Button>
            </div>
          ) : (
            <p className="text-sm text-muted-foreground">The team is still writing. You can mark it once they send it in, or 15 minutes after play stops.</p>
          )}
        </CardContent>
      )}
    </Card>
  );
}
