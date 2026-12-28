import { Loader2, Search, Settings2 } from 'lucide-react';
import { useState } from 'react';
import { useMe, useScenarioCatalog, useScenarioReadiness } from '@/api/hooks';
import { EmptyState } from '@/components/EmptyState';
import { ErrorNote } from '@/components/ErrorNote';
import { PageHeader } from '@/components/PageHeader';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';
import { searchText } from './helpers';
import { readinessChip } from './install';
import { ScenarioCard } from './ScenarioCard';
import { ScenariosDialog } from './ScenariosDialog';
import { useScenarioJob } from './useScenarioJob';

export function OrganizationsPage() {
  const { data, isLoading, isError, error, refetch } = useScenarioCatalog();
  const readiness = useScenarioReadiness();
  const isAdmin = useMe().data?.role === 'admin';
  const { job, running, start } = useScenarioJob(isAdmin);
  const [manage, setManage] = useState(false);
  const [query, setQuery] = useState('');
  const q = query.trim().toLowerCase();
  const rows = (data ?? []).filter((s) => !q || searchText(s).includes(q));
  const stateOf = (name: string) => {
    const found = readiness.data?.find((r) => r.name === name);
    return found ? readinessChip(found.status) : undefined;
  };

  return (
    <>
      <PageHeader
        title="Organizations"
        description="The companies players attack and defend. Open one to see its machines, attack path and weaknesses."
        actions={
          isAdmin ? (
            <Button variant="outline" onClick={() => setManage(true)}>
              <Settings2 className="mr-1.5 h-4 w-4" aria-hidden /> Manage scenarios
            </Button>
          ) : undefined
        }
      />
      {running && job && (
        <div role="status" className="mb-4 flex max-w-4xl flex-wrap items-center gap-3 rounded-lg border border-border bg-card px-4 py-3">
          <Loader2 className="h-4 w-4 shrink-0 animate-spin" aria-hidden />
          <span className="min-w-0 flex-1">
            <b className="font-semibold">{job.action === 'uninstall' ? 'Uninstalling' : 'Installing'} {job.title ?? job.scenario}.</b> {job.message}
          </span>
          <Button size="sm" variant="outline" onClick={() => setManage(true)}>Details</Button>
        </div>
      )}
      {isLoading ? (
        <div className="flex max-w-4xl flex-col gap-3">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-32 w-full" />
          ))}
        </div>
      ) : isError && !data ? (
        <ErrorNote title="The organizations could not be loaded." error={error} onRetry={() => void refetch()} />
      ) : !data?.length ? (
        <EmptyState
          title="No organizations yet"
          hint={isAdmin ? 'Install a scenario to add its organization.' : 'An admin can add one by installing a scenario.'}
          action={isAdmin ? <Button onClick={() => setManage(true)}>Manage scenarios</Button> : undefined}
        />
      ) : (
        <>
          <div className="relative mb-4 max-w-sm">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" aria-hidden />
            <Input className="pl-9" placeholder="Find by name, topic or weakness" aria-label="Find an organization" value={query} onChange={(e) => setQuery(e.target.value)} />
          </div>
          {rows.length === 0 ? (
            <EmptyState title="No organizations match your search" hint="Try a name, a topic such as “dmz”, or a weakness." action={<Button variant="outline" onClick={() => setQuery('')}>Clear search</Button>} />
          ) : (
            <ul className="flex max-w-4xl flex-col gap-3">
              {rows.map((s) => (
                <li key={s.id}>
                  <ScenarioCard scenario={s} href={`/organizations/${s.id}`} state={stateOf(s.name)} />
                </li>
              ))}
            </ul>
          )}
        </>
      )}
      {isAdmin && <ScenariosDialog open={manage} onOpenChange={setManage} job={job} running={running} start={start} />}
    </>
  );
}
