import { useState } from 'react';
import { Link } from 'react-router-dom';
import { EmptyState } from '@/components/EmptyState';
import { ErrorNote } from '@/components/ErrorNote';
import { PageHeader } from '@/components/PageHeader';
import { StatusChip } from '@/components/StatusChip';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';
import { formatWhen } from '@/lib/utils';
import { players } from '../competition/api';
import { type ReportRow, useReports } from './api';
import { format, searchReports, shortResult } from './summary';

/** Every finished exercise with its result, newest first. A report is what an exercise left behind, so there is nothing to author. */
export function ReportsPage() {
  return (
    <>
      <PageHeader title="Reports" description="Who won, and how it played, for every finished exercise." />
      <Reports />
    </>
  );
}

function Reports() {
  const { data, error, refetch } = useReports();
  const [query, setQuery] = useState('');

  if (!data) return error ? <ErrorNote title="The reports could not be loaded." error={error} onRetry={() => void refetch()} /> : <Skeleton className="h-40 w-full" />;
  const shown = searchReports(data, query);
  return (
    <div className="space-y-4">
      {error && <ErrorNote title="Could not refresh, so a new report may be missing." error={error} onRetry={() => void refetch()} />}
      {data.length === 0 ? (
        <EmptyState title="No finished exercises yet" hint="An exercise appears here once it was started and stopped." />
      ) : (
        <>
          <Input type="search" aria-label="Search reports" placeholder="Search by exercise, organization or winner" className="max-w-md" value={query} onChange={(e) => setQuery(e.target.value)} />
          {shown.length === 0 ? (
            <EmptyState title="No report matches your search" />
          ) : (
            <ul className="divide-y divide-border overflow-hidden rounded-lg border border-border bg-card">
              {shown.map((r) => (
                <Row key={r.id} report={r} />
              ))}
            </ul>
          )}
        </>
      )}
    </div>
  );
}

function Row({ report: r }: { report: ReportRow }) {
  const result = shortResult(r.result);
  return (
    <li>
      <Link to={`/reports/${r.id}`} className="flex flex-wrap items-center gap-x-6 gap-y-1 px-4 py-3 hover:bg-muted">
        <span className="min-w-0 flex-1 basis-64">
          <span className="block break-words font-medium">
            {r.title} {r.status === 'cancelled' && <StatusChip status={r.status} />}
          </span>
          <span className="block text-xs text-muted-foreground">{[r.organization, format(r.type), players(r.players), formatWhen(r.ended_at ?? r.started_at)].filter(Boolean).join(' · ')}</span>
        </span>
        <span className="sm:text-right">
          <span className="mr-2 font-semibold sm:mr-0 sm:block">{result.who}</span>
          <span className="text-xs tabular-nums text-muted-foreground">{result.points}</span>
        </span>
      </Link>
    </li>
  );
}
