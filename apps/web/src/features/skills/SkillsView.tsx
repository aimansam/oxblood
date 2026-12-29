import { Printer } from 'lucide-react';
import { useEffect } from 'react';
import { EmptyState } from '@/components/EmptyState';
import { Chip } from '@/components/StatusChip';
import { Button } from '@/components/ui/button';
import { cn, formatWhen } from '@/lib/utils';
import { PageHeader } from '@/components/PageHeader';
import type { Job, SkillRecord } from './api';
import { STATES } from './words';

type Statement = Job['statements'][number];

/** One player's practice record over all exercises. `mine`: the player reads their own. Made to be printed too. */
export function SkillsView({ record, mine }: { record: SkillRecord; mine: boolean }) {
  // Also the name a browser gives the PDF.
  useEffect(() => {
    const before = document.title;
    document.title = `${record.user} practice record`;
    return () => {
      document.title = before;
    };
  }, [record.user]);

  const nothing = record.jobs.every((job) => job.statements.length === 0);
  return (
    <>
      <div className="print:hidden">
        <PageHeader
          title={mine ? 'My skills' : `Skills of ${record.user}`}
          description={mine ? 'The work skills you practised in your exercises, with the proof.' : 'The work skills this player practised, over all exercises.'}
          actions={
            !nothing && (
              <Button onClick={() => window.print()}>
                <Printer className="h-4 w-4" aria-hidden /> Print or save as PDF
              </Button>
            )
          }
        />
      </div>
      <div className="hidden pb-6 print:block">
        <p className="text-2xl font-extrabold tracking-tight">Practice record</p>
        <p>
          {record.user}, {formatWhen(new Date().toISOString(), { dateStyle: 'long' })}
        </p>
      </div>
      {nothing ? (
        <EmptyState title="No skills yet" hint={mine ? 'Capture a flag in an exercise. What you practised is listed here.' : 'They appear here once this player has practised one in an exercise.'} />
      ) : (
        <div className="space-y-6">
          {record.positions.length > 0 && (
            <p>
              <b className="font-semibold">Positions so far:</b> {record.positions.map((p) => (p.times > 1 ? `${p.name} (${p.times} times)` : p.name)).join(', ')}
            </p>
          )}
          {record.jobs.map((job) => (
            <JobCard key={job.code} job={job} mine={mine} />
          ))}
        </div>
      )}
      <p className="mt-6 max-w-3xl text-xs text-muted-foreground">
        A record of practice, not a certificate. The jobs, tasks and skills come from the NICE Workforce Framework for Cybersecurity, version {record.version}, by NIST. Which step counts for which skill was decided by the makers of the exercises,
        not by NIST.
      </p>
    </>
  );
}

function JobCard({ job, mine }: { job: Job; mine: boolean }) {
  const shown = (kind: Statement['kind']) => job.statements.filter((s) => s.kind === kind && s.state === 'shown').length;
  return (
    <section aria-label={job.name} className={cn('panel rounded-lg p-4 sm:p-6', job.statements.length === 0 && 'print:hidden')}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-3">
        <h2 className="text-lg font-bold tracking-tight">{job.name}</h2>
        <span className="text-xs text-muted-foreground">
          {job.side === 'red' ? 'Red' : 'Blue'} · {job.code}
        </span>
      </div>
      {job.statements.length === 0 ? (
        <p className="text-muted-foreground">{!job.measured ? 'Not measured yet: no exercise records these skills so far.' : job.played ? 'Nothing yet.' : `${mine ? 'You have' : 'This player has'} not played ${job.side === 'red' ? 'Red' : 'Blue'} yet.`}</p>
      ) : (
        <>
          <p className="mb-4 text-muted-foreground">
            {mine ? 'You have' : 'This player has'} shown {shown('skill')} of the {job.skills} skills and {shown('task')} of the {job.tasks} tasks of this job.
          </p>
          <Statements title="Skills" items={job.statements.filter((s) => s.kind === 'skill')} mine={mine} />
          <Statements title="Tasks" items={job.statements.filter((s) => s.kind === 'task')} mine={mine} />
        </>
      )}
    </section>
  );
}

function Statements({ title, items, mine }: { title: string; items: Statement[]; mine: boolean }) {
  if (items.length === 0) return null;
  return (
    <>
      <h3 className="hud-label mt-4">{title}</h3>
      <ul className="divide-y divide-border">
        {items.map((s) => (
          <li key={s.code} className="py-3">
            <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
              <span className="min-w-0 font-medium">
                {s.label} <span className="whitespace-nowrap text-xs font-normal text-muted-foreground">{s.code}</span>
              </span>
              <Chip label={mine ? STATES[s.state].mine : STATES[s.state].theirs} tone={STATES[s.state].tone} />
            </div>
            {s.proofs.length > 0 && (
              <ul className="mt-1 space-y-0.5 text-xs text-muted-foreground">
                {s.proofs.map((p, i) => (
                  <li key={i} className="break-words">
                    {[p.exercise, p.round && `round ${p.round}`, p.step.replace(/\.$/, ''), formatWhen(p.at)].filter(Boolean).join(' · ')}
                    {p.state === 'team' && ' · by a teammate'}
                  </li>
                ))}
              </ul>
            )}
          </li>
        ))}
      </ul>
    </>
  );
}
