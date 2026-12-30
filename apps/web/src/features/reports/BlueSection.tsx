import { Chip, type Tone } from '@/components/StatusChip';
import type { Report } from './api';

type Blue = NonNullable<Report['blue']>[number];

const QUESTION: Record<Blue['questions'][number]['state'], [string, Tone]> = {
  right: ['Right', 'success'],
  wrong: ['Wrong', 'danger'],
  open: ['Not answered', 'neutral'],
  not_reached: ['Red never got here: half points', 'info'],
};
const FIX: Record<NonNullable<Blue['fixes']>[number]['state'], [string, Tone]> = {
  fixed: ['Fixed', 'success'],
  undone: ['Undone before the end', 'danger'],
  open: ['Not fixed', 'neutral'],
};
const REPORT = { missing: 'Not written.', draft: 'Never sent in.', submitted: 'Waiting to be marked.', marked: '' };
const PARTS = [
  ['questions', 'Questions'],
  ['fixes', 'Fixes'],
  ['bonus', 'First-team bonus'],
  ['services', 'Services down'],
  ['report', 'Incident report'],
] as const;

/** What each Blue side did in each round, and where every point came from. */
export function BlueSection({ rounds }: { rounds: Blue[] }) {
  return (
    <div className="space-y-4">
      {rounds.map((r, i) => (
        <BlueRound key={i} blue={r} />
      ))}
    </div>
  );
}

function BlueRound({ blue: { round, team, points, questions, fixes = [], report } }: { blue: Blue }) {
  const total = PARTS.reduce((sum, [key]) => sum + (points[key] ?? 0), 0);
  return (
    <article className="panel space-y-3 rounded-lg p-4">
      <header className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h3 className="font-semibold">{[round, team].filter(Boolean).join(' · ') || 'Blue side'}</h3>
        <b className="tabular-nums">{total} points</b>
      </header>
      <p className="text-sm text-muted-foreground">
        {PARTS.filter(([key]) => points[key])
          .map(([key, label]) => `${label} ${points[key]}`)
          .join(' · ') || 'No points.'}
      </p>
      <ul className="divide-y divide-border text-sm">
        {questions.map((q) => (
          <Line key={q.prompt} text={q.prompt} chip={QUESTION[q.state]} more={[q.answer && `answered ${q.answer}`, q.tries > 1 && `${q.tries} tries`, `worth ${q.worth}`]} />
        ))}
        {fixes.map((f) => (
          <Line key={f.prompt} text={f.prompt} chip={FIX[f.state]} more={[`worth ${f.worth}`]} />
        ))}
      </ul>
      {report && (
        <div className="text-sm">
          <h4 className="font-semibold">Incident report</h4>
          {REPORT[report.status] && <p className="text-muted-foreground">{REPORT[report.status]}</p>}
          <ul>
            {(report.marks ?? []).map((m) => (
              <li key={m.part} className="break-words">
                {m.part}: <b className="font-semibold tabular-nums">{m.score}</b>
                {m.reason && <span className="text-muted-foreground"> · {m.reason}</span>}
              </li>
            ))}
          </ul>
        </div>
      )}
    </article>
  );
}

const Line = ({ text, chip: [label, tone], more }: { text: string; chip: [string, Tone]; more: (string | false | null | undefined)[] }) => (
  <li className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 py-1.5">
    <span className="min-w-0 break-words">
      {text} <span className="text-xs text-muted-foreground">{more.filter(Boolean).join(', ')}</span>
    </span>
    <Chip label={label} tone={tone} />
  </li>
);
