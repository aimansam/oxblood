import { useState } from 'react';
import { errorText } from '@/api/errors';
import { Chip, type Tone } from '@/components/StatusChip';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';
import type { Mission } from './api';
import { type AnswerResult, type Question, useAnswerQuestion, useQuestions } from './questions';

/**
 * The Blue investigation questions on the mission page: the prompt, points and tries left, an
 * answer box while the exercise is live, and the team's answer once it is right. The server never
 * sends an unanswered question's answer, so nothing here can leak one.
 */
export function Questions({ mission: m }: { mission: Mission }) {
  const playing = m.state === 'live' || m.state === 'paused';
  const show = m.side === 'blue' && (playing || m.state === 'ended');
  const query = useQuestions(m.id, show);
  if (!show) return null;
  if (!query.data) return query.isError ? null : <Skeleton className="h-24 w-full" />;
  if (query.data.length === 0) return null;

  return (
    <section aria-label="Investigation questions" className="space-y-3 rounded-lg border border-border bg-card p-4">
      <div>
        <h2 className="font-semibold">Investigation</h2>
        <p className="text-sm text-muted-foreground">Read the logs and answer. Times count within a minute, by the machine's clock. Three tries each.</p>
      </div>
      <ul className="space-y-3">
        {query.data.map((q) => (
          <QuestionItem key={q.id} drillId={m.id} question={q} live={m.state === 'live'} />
        ))}
      </ul>
    </section>
  );
}

function status(q: Question): { label: string; tone: Tone } {
  if (q.correct) return { label: 'Correct', tone: 'success' };
  if (q.tries_left === 0) return { label: 'No tries left', tone: 'danger' };
  return { label: `${q.tries_left} ${q.tries_left === 1 ? 'try' : 'tries'} left`, tone: 'neutral' };
}

function QuestionItem({ drillId, question: q, live }: { drillId: number; question: Question; live: boolean }) {
  const [answer, setAnswer] = useState('');
  const [note, setNote] = useState<string | null>(null);
  const answerQuestion = useAnswerQuestion(drillId);
  const { label, tone } = status(q);
  const canAnswer = live && !q.correct && q.tries_left > 0;

  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    const value = answer.trim();
    if (!value || answerQuestion.isPending) return;
    answerQuestion.mutate(
      { questionId: q.id, answer: value },
      {
        onSuccess: (result: AnswerResult) => {
          setNote(reply(result));
          if (result.is_correct) setAnswer('');
        },
        onError: (error) => setNote(errorText(error, 'That answer could not be sent.')),
      },
    );
  };

  return (
    <li className="space-y-2 rounded-md bg-muted p-3">
      <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
        <span className="min-w-0 break-words font-medium">{q.prompt}</span>
        <span className="flex shrink-0 items-center gap-2">
          <span className="text-xs text-muted-foreground tabular-nums">{q.points} pts</span>
          <Chip label={label} tone={tone} />
        </span>
      </div>
      {q.correct ? (
        <p className="text-sm">
          Your answer: <b className="font-semibold">{q.your_answer}</b>
        </p>
      ) : canAnswer ? (
        <form className="flex flex-wrap gap-2" onSubmit={submit}>
          <Input
            aria-label={`Answer: ${q.prompt}`}
            value={answer}
            onChange={(event) => setAnswer(event.target.value)}
            placeholder={q.field === 'time' ? 'HH:MM (24-hour, server time)' : 'Your answer'}
            className="sm:flex-1"
            disabled={answerQuestion.isPending}
          />
          <Button type="submit" disabled={answerQuestion.isPending || answer.trim() === ''}>
            {answerQuestion.isPending ? 'Checking…' : 'Answer'}
          </Button>
        </form>
      ) : null}
      {note && (
        <p role="status" className="text-sm text-muted-foreground">
          {note}
        </p>
      )}
    </li>
  );
}

function reply(result: AnswerResult): string {
  if (result.is_correct) {
    const bonus = result.first_blood ? ` (+${result.first_blood_bonus} first-answer bonus)` : '';
    return `Correct. +${result.points_earned} points${bonus}.`;
  }
  return result.message ?? `Not right. ${result.tries_left} ${result.tries_left === 1 ? 'try' : 'tries'} left.`;
}
