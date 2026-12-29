import type { UseQueryResult } from '@tanstack/react-query';
import { ArrowLeft } from 'lucide-react';
import { Link, useParams } from 'react-router-dom';
import { ApiError } from '@/api/errors';
import { EmptyState } from '@/components/EmptyState';
import { ErrorNote } from '@/components/ErrorNote';
import { PageHeader } from '@/components/PageHeader';
import { Skeleton } from '@/components/ui/skeleton';
import { SkillsView } from './SkillsView';
import { type SkillRecord, useMySkills, usePlayerSkills } from './api';

/** A player's own record. */
export function MySkillsPage() {
  const record = useMySkills();
  return (
    <div className="mx-auto max-w-3xl px-4 py-6 sm:px-6 sm:py-10 print:max-w-none print:p-0">
      <Back to="/mission">My mission</Back>
      <Loaded record={record} mine />
    </div>
  );
}

/** The same record, for the teacher. */
export function PlayerSkillsPage() {
  const { id } = useParams();
  return (
    <div className="max-w-3xl print:max-w-none">
      <Back to="/players">Players</Back>
      {Number(id) > 0 ? <OfPlayer key={id} userId={Number(id)} /> : <NotFound />}
    </div>
  );
}

const OfPlayer = ({ userId }: { userId: number }) => <Loaded record={usePlayerSkills(userId)} mine={false} />;

const Back = ({ to, children }: { to: string; children: string }) => (
  <Link to={to} className="mb-4 inline-flex items-center gap-1 text-muted-foreground hover:text-foreground print:hidden">
    <ArrowLeft className="h-4 w-4" aria-hidden /> {children}
  </Link>
);

const NotFound = () => (
  <>
    <PageHeader title="Skills" />
    <EmptyState title="This player was not found" hint="The account may have been deleted. The report of an exercise still has its skills." />
  </>
);

function Loaded({ record, mine }: { record: UseQueryResult<SkillRecord>; mine: boolean }) {
  const { data, error, refetch } = record;
  if (data) return <SkillsView record={data} mine={mine} />;
  if (!mine && error instanceof ApiError && error.status === 404) return <NotFound />;
  return (
    <>
      <PageHeader title={mine ? 'My skills' : 'Skills'} />
      {error ? <ErrorNote title="The skills could not be loaded." error={error} onRetry={() => void refetch()} /> : <Skeleton className="h-64 w-full" />}
    </>
  );
}
