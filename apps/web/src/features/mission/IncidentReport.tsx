import { useState } from 'react';
import { errorText } from '@/api/errors';
import { Chip, type Tone } from '@/components/StatusChip';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/field';
import { Skeleton } from '@/components/ui/skeleton';
import { formatWhen } from '@/lib/utils';
import type { Mission } from './api';
import { type Report, useReport, useWriteReport } from './report';

/** One part's mark, as the operator left it. The marks map is untyped, so it is read loosely. */
interface PartMark {
  score: number;
  reason: string;
}

function partMark(marks: Record<string, unknown>, key: string): PartMark | null {
  const entry = marks[key];
  if (entry && typeof entry === 'object' && 'score' in entry) {
    const e = entry as { score: unknown; reason?: unknown };
    return { score: Number(e.score) || 0, reason: typeof e.reason === 'string' ? e.reason : '' };
  }
  return null;
}

function statusChip(status: string): { label: string; tone: Tone } {
  if (status === 'marked') return { label: 'Marked', tone: 'success' };
  if (status === 'submitted') return { label: 'Sent in', tone: 'info' };
  return { label: 'Draft', tone: 'neutral' };
}

/**
 * The Blue incident report on the mission page: five short parts the team writes together, with the
 * times they already answered offered as a start. Any Blue player may write; the captain sends it in.
 * It stays after the round, when the team has no side any more: that is when most of it is written.
 */
export function IncidentReport({ mission: m }: { mission: Mission }) {
  const playing = m.state === 'live' || m.state === 'paused';
  // A team that has not defended yet gets a refusal from the server, and sees nothing here.
  const show = (m.team_play || m.side === 'blue') && (playing || m.state === 'ended');
  const query = useReport(m.id, show);
  if (!show) return null;
  if (!query.data) return query.isError ? null : <Skeleton className="h-40 w-full" />;
  const report = query.data;
  if (!report.enabled) return null;
  return <ReportForm key={report.round ?? ''} drillId={m.id} report={report} />;
}

function ReportForm({ drillId, report }: { drillId: number; report: Report }) {
  // Only what this player changed; the rest follows what teammates save.
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [note, setNote] = useState<string | null>(null);
  const { save, submit } = useWriteReport(drillId);
  const busy = save.isPending || submit.isPending;
  const marked = report.status === 'marked';
  const { label, tone } = statusChip(report.status);

  const onSave = () => {
    if (busy) return;
    save.mutate(edits, {
      onSuccess: () => {
        setEdits({});
        setNote('Saved.');
      },
      onError: (error) => setNote(errorText(error, 'The report could not be saved.')),
    });
  };
  const onSubmit = () => {
    if (busy) return;
    submit.mutate(edits, {
      onSuccess: () => {
        setEdits({});
        setNote('Sent in for marking.');
      },
      onError: (error) => setNote(errorText(error, 'The report could not be sent in.')),
    });
  };

  return (
    <section aria-label="Incident report" className="space-y-3 rounded-lg border border-border bg-card p-4">
      <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
        <div>
          <h2 className="font-semibold">Incident report{report.round ? `: ${report.round}` : ''}</h2>
          <p className="text-sm text-muted-foreground">
            {marked ? 'Marked by your operator.' : 'Write it together. Short and plain, so a manager can follow it.'}
            {report.can_edit && ` ${report.closes_at ? `Open until ${formatWhen(report.closes_at, { timeStyle: 'short' })}.` : 'You can still write for 15 minutes after play stops.'}`}
          </p>
        </div>
        <span className="flex shrink-0 items-center gap-2">
          {marked && <span className="text-xs text-muted-foreground tabular-nums">{report.points} / 100 pts</span>}
          <Chip label={label} tone={tone} />
        </span>
      </div>

      {report.prefill.length > 0 && !marked && (
        <div className="rounded-md bg-muted p-3 text-sm">
          <p className="font-medium">Times you answered — a start for the timeline:</p>
          <ul className="mt-1 space-y-0.5 text-muted-foreground">
            {report.prefill.map((p, i) => (
              <li key={i} className="break-words">
                {p.prompt} <b className="font-semibold tabular-nums text-foreground">{p.answer}</b>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="space-y-4">
        {report.parts.map((part) => {
          const mark = partMark(report.marks, part.key);
          return (
            <div key={part.key} className="space-y-1">
              <div className="flex flex-wrap items-baseline justify-between gap-x-3">
                <label htmlFor={`report-${part.key}`} className="font-medium">
                  {part.title}
                </label>
                {marked && mark && <span className="text-xs text-muted-foreground tabular-nums">{mark.score} / 20</span>}
              </div>
              <p className="text-xs text-muted-foreground">{part.help}</p>
              {report.can_edit ? (
                <Textarea
                  id={`report-${part.key}`}
                  value={edits[part.key] ?? report.answers[part.key] ?? ''}
                  onChange={(e) => setEdits((d) => ({ ...d, [part.key]: e.target.value }))}
                  maxLength={2000}
                  disabled={busy}
                />
              ) : (
                <p className="whitespace-pre-wrap break-words rounded-md bg-muted p-3 text-sm">{report.answers[part.key] || <span className="text-muted-foreground">Left blank.</span>}</p>
              )}
              {marked && mark?.reason && <p className="text-xs text-muted-foreground">Operator: {mark.reason}</p>}
            </div>
          );
        })}
      </div>

      {report.can_edit && (
        <div className="flex flex-wrap items-center gap-2">
          <Button type="button" variant="outline" onClick={onSave} disabled={busy}>
            {save.isPending ? 'Saving…' : 'Save draft'}
          </Button>
          {report.can_submit ? (
            <Button type="button" onClick={onSubmit} disabled={busy}>
              {submit.isPending ? 'Sending…' : report.status === 'submitted' ? 'Send in again' : 'Send in for marking'}
            </Button>
          ) : (
            <span className="text-sm text-muted-foreground">Your team captain sends it in.</span>
          )}
        </div>
      )}
      {!report.can_edit && !marked && <p className="text-sm text-muted-foreground">The time to write is over. Your operator marks the report.</p>}
      {note && (
        <p role="status" className="text-sm text-muted-foreground">
          {note}
        </p>
      )}
    </section>
  );
}
