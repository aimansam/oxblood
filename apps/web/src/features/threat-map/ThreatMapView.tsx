import { useQuery } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { Link, useParams } from 'react-router-dom';
import { drillsApi } from '@/api/drills';
import { ApiError } from '@/api/errors';
import { useDrills, useMe } from '@/api/hooks';
import { EmptyState } from '@/components/EmptyState';
import { ErrorNote } from '@/components/ErrorNote';
import { isParticipant } from '@/components/RequireAuth';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { LiveRangeReact } from './LiveRangeReact';

/** Route component for /live/:id. */
export function ThreatMapPage() {
  const { id } = useParams();
  const drills = useDrills();
  const me = useMe();
  const listed = drills.data?.find((d) => String(d.id) === id);
  // A player's list leaves out exercises that are over, so one that just ended has to be asked for.
  const one = useQuery({ queryKey: ['drill', id], enabled: drills.isSuccess && !listed, retry: false, queryFn: () => drillsApi.get(Number(id)) });
  const player = isParticipant(me.data?.role);
  const back = (
    <Button asChild variant="secondary">
      <Link to={player ? '/mission' : '/exercises'}>{player ? 'Back to my mission' : 'Back to exercises'}</Link>
    </Button>
  );

  if (!drills.data && drills.isError) {
    return (
      <Page>
        <ErrorNote title="The exercise could not be loaded." error={drills.error} onRetry={() => void drills.refetch()} />
        {back}
      </Page>
    );
  }
  const drill = listed ?? one.data;
  if (!me.data || !drills.data || (!drill && one.isLoading)) {
    return (
      <div className="p-8">
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }
  // The server closes an exercise to its players the moment it is over, with a 409.
  const closed = player && !listed && one.error instanceof ApiError && one.error.status === 409;
  if (closed) {
    return (
      <Page>
        <EmptyState title="This exercise has ended" hint="The machines are closed and flags no longer count. Thank you for playing." action={back} />
      </Page>
    );
  }
  if (!drill) {
    const gone = one.error instanceof ApiError && one.error.status < 500;
    return (
      <Page>
        {gone ? (
          <EmptyState title="This exercise is not available" hint={player ? 'You are not in it, or it was deleted.' : 'It was deleted, or the link is wrong.'} action={back} />
        ) : (
          <>
            <ErrorNote title="The exercise could not be loaded." error={one.error} onRetry={() => void one.refetch()} />
            {back}
          </>
        )}
      </Page>
    );
  }
  if (player && drill.status === 'scheduled') {
    return (
      <Page>
        <EmptyState title={`${drill.title} has not started yet`} hint="The map opens here by itself when it starts." action={back} />
      </Page>
    );
  }
  return <LiveRangeReact drill={drill} user={me.data} />;
}

const Page = ({ children }: { children: ReactNode }) => <main className="mx-auto max-w-xl space-y-4 px-6 py-16">{children}</main>;
