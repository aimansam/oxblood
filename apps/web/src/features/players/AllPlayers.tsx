import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { api, unwrap } from '@/api/client';
import { EmptyState } from '@/components/EmptyState';
import { ErrorNote } from '@/components/ErrorNote';
import { StatusChip } from '@/components/StatusChip';
import { Select } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';
import { cn, formatWhen } from '@/lib/utils';
import { filterPlayers, splitExercises, type SideFilter } from './allPlayers';

/** Every Red and Blue account: side, last sign-in, and the exercises they are in. */
export function AllPlayers() {
  const players = useQuery({
    queryKey: ['players'],
    refetchInterval: 15_000,
    queryFn: async () => (await api.GET('/api/v2/players').then(unwrap)).players,
  });
  const [query, setQuery] = useState('');
  const [side, setSide] = useState<SideFilter>('all');

  if (players.isLoading) return <Skeleton className="h-64 w-full" />;
  if (!players.data) return <ErrorNote error={players.error} onRetry={() => void players.refetch()} />;
  const all = players.data;
  if (all.length === 0) return <EmptyState title="No players yet" hint="Open By exercise to add players to an exercise. They will be listed here." />;

  const rows = filterPlayers(all, query, side);
  return (
    <section aria-label="All players">
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <Input className="max-w-xs" placeholder="Find a player, team or exercise" aria-label="Find a player" value={query} onChange={(e) => setQuery(e.target.value)} />
        <Select aria-label="Side" className="w-32" value={side} onChange={(e) => setSide(e.target.value as SideFilter)}>
          <option value="all">Both sides</option>
          <option value="red">Red</option>
          <option value="blue">Blue</option>
        </Select>
        <span className="text-muted-foreground" aria-live="polite">
          {rows.length === all.length ? `${all.length} player${all.length === 1 ? '' : 's'}` : `${rows.length} of ${all.length} players`}
        </span>
      </div>
      {rows.length === 0 ? (
        <EmptyState title="No players match" hint="Try another name or side." />
      ) : (
        <div className="overflow-x-auto rounded-lg border border-border">
          <table className="w-full text-left">
            <thead className="border-b border-border text-xs uppercase tracking-wide text-muted-foreground">
              <tr>
                <th className="px-4 py-2">Player</th>
                <th className="px-4 py-2">Side</th>
                <th className="px-4 py-2">Last sign-in</th>
                <th className="px-4 py-2">Exercises</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {rows.map((p) => {
                const { current, past } = splitExercises(p);
                return (
                  <tr key={p.id} className="align-top">
                    <td className="px-4 py-2.5 font-medium">
                      {p.sub}
                      {p.disabled && <span className="ml-2 text-xs font-normal text-danger">disabled</span>}
                    </td>
                    <td className={cn('px-4 py-2.5 font-semibold capitalize', p.role === 'red' ? 'text-danger' : 'text-info')}>{p.role}</td>
                    <td className="whitespace-nowrap px-4 py-2.5 text-muted-foreground">{p.last_login_at ? formatWhen(p.last_login_at) : 'never'}</td>
                    <td className="space-y-1 px-4 py-2.5">
                      {current.map((e) => (
                        <div key={e.drill_id} className="flex flex-wrap items-center gap-2">
                          <Link to={`/players?drill=${e.drill_id}`} className="underline-offset-2 hover:underline">
                            {e.title}
                          </Link>
                          {e.team && <span className="text-xs text-muted-foreground">{e.team}</span>}
                          <StatusChip status={e.status} />
                        </div>
                      ))}
                      {past > 0 && <div className="text-xs text-muted-foreground">{past} finished</div>}
                      {p.exercises.length === 0 && <span className="text-muted-foreground">none</span>}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
