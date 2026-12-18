import { Download, Search } from 'lucide-react';
import { useState } from 'react';
import { useMe, useScenarioCatalog } from '@/api/hooks';
import { Button } from '@/components/ui/button';
import { EmptyState } from '@/components/EmptyState';
import { ErrorNote } from '@/components/ErrorNote';
import { PageHeader } from '@/components/PageHeader';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';
import { organization, scenarioName } from './helpers';
import { ScenarioCard } from './ScenarioCard';
import { InstallScenarioDialog } from './InstallScenarioDialog';

export function OrganizationsPage() {
  const { data, isLoading, isError, error, refetch } = useScenarioCatalog();
  const { data: me } = useMe();
  const isAdmin = me?.role === 'admin';
  const [installOpen, setInstallOpen] = useState(false);
  const [query, setQuery] = useState('');
  const q = query.trim().toLowerCase();
  const rows = (data ?? []).filter(
    (s) => !q || organization(s).toLowerCase().includes(q) || scenarioName(s).toLowerCase().includes(q) || JSON.stringify(s.vulnerabilities ?? []).toLowerCase().includes(q),
  );

  return (
    <>
      <PageHeader
        title="Organizations"
        description="Choose an organization to review its attack path and verified weaknesses."
        actions={
          isAdmin ? (
            <Button variant="outline" onClick={() => setInstallOpen(true)}>
              <Download className="mr-1.5 h-4 w-4" /> Install scenario
            </Button>
          ) : undefined
        }
      />
      <div className="relative mb-4 max-w-sm">
        <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" />
        <Input className="pl-9" placeholder="Find an organization or CVE" aria-label="Find an organization or CVE" value={query} onChange={(e) => setQuery(e.target.value)} />
      </div>
      {isError && <ErrorNote error={error} onRetry={() => refetch()} />}
      {isLoading ? (
        <div className="flex max-w-4xl flex-col gap-3">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-32 w-full" />
          ))}
        </div>
      ) : rows.length === 0 ? (
        <EmptyState
          title={query ? 'No organizations match your search' : 'No organizations loaded'}
          hint={query ? 'Try a different name or CVE.' : isAdmin ? 'Install a scenario from the catalog to get started.' : 'Add a scenario YAML and restart the API to load one.'}
          action={!query && isAdmin ? <Button onClick={() => setInstallOpen(true)}>Install scenario</Button> : undefined}
        />
      ) : (
        <ul className="flex max-w-4xl flex-col gap-3">
          {rows.map((s) => (
            <li key={s.id}>
              <ScenarioCard scenario={s} href={`/organizations/${s.id}`} />
            </li>
          ))}
        </ul>
      )}
      {isAdmin && <InstallScenarioDialog open={installOpen} onOpenChange={setInstallOpen} />}
    </>
  );
}
