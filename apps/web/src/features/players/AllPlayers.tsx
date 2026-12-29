import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { EmptyState } from '@/components/EmptyState';
import { ErrorNote } from '@/components/ErrorNote';
import { StatusChip } from '@/components/StatusChip';
import { Button } from '@/components/ui/button';
import { Select } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';
import { cn, formatWhen } from '@/lib/utils';
import { lastSignIn } from '../teams/api';
import { filterPlayers, type Player, playersQuery, splitExercises, type SideFilter } from './allPlayers';
import { NewPassword, ROW_BUTTON } from './NewPassword';

/** Every Red and Blue account: side, last sign-in, and the exercises they are in. */
export function AllPlayers() {
  const players = useQuery({
    ...playersQuery,
    refetchInterval: 15_000,
  });
  const [query, setQuery] = useState('');
  const [side, setSide] = useState<SideFilter>('all');

  if (players.isLoading) return <Skeleton className="h-64 w-full" />;
  if (!players.data) return <ErrorNote title="The players could not be loaded." error={players.error} onRetry={() => void players.refetch()} />;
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
          {/* On a phone every player is a block: four columns do not fit, and the exercises were cut off. */}
          <table className="block w-full text-left sm:table">
            <thead className="hidden border-b border-border text-xs uppercase tracking-wide text-muted-foreground sm:table-header-group">
              <tr>
                <th className="px-4 py-2">Player</th>
                <th className="px-4 py-2">Side</th>
                <th className="px-4 py-2">Last sign-in</th>
                <th className="px-4 py-2">Exercises</th>
                <th className="px-4 py-2">
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody className="block divide-y divide-border sm:table-row-group">
              {rows.map((p) => {
                const { current, past } = splitExercises(p);
                return (
                  <tr key={p.id} className="flex flex-wrap items-baseline gap-x-3 px-4 py-2.5 align-top sm:table-row">
                    <td className="break-all font-medium sm:px-4 sm:py-2.5">
                      {p.sub}
                      {p.disabled && <span className="ml-2 text-xs font-normal text-danger">disabled</span>}
                    </td>
                    <td className={cn('font-semibold capitalize sm:px-4 sm:py-2.5', p.role === 'red' ? 'text-danger' : 'text-info')}>{p.role}</td>
                    <td className="whitespace-nowrap text-muted-foreground sm:px-4 sm:py-2.5">
                      <span className="sm:hidden">{lastSignIn(p.last_login_at)}</span>
                      <span className="hidden sm:inline">{p.last_login_at ? formatWhen(p.last_login_at) : 'never'}</span>
                    </td>
                    <td className="w-full space-y-1 py-1 sm:w-auto sm:px-4 sm:py-2.5">
                      {current.map((e) => (
                        <div key={e.drill_id} className="flex flex-wrap items-center gap-2">
                          <Link to={`/players?drill=${e.drill_id}`} className="underline-offset-2 hover:underline">
                            {e.title}
                          </Link>
                          {e.team && <span className="text-xs text-muted-foreground">{e.team}</span>}
                          <StatusChip status={e.status} />
                        </div>
                      ))}
                      {past.length > 0 && <Finished exercises={past} />}
                      {p.exercises.length === 0 && <span className="text-muted-foreground">Not in an exercise</span>}
                    </td>
                    <td className="-ml-2 sm:ml-0 sm:whitespace-nowrap sm:py-1.5 sm:pr-2 sm:text-right">
                      <Button size="sm" variant="ghost" className={ROW_BUTTON} asChild>
                        <Link to={`/players/${p.id}/skills`} aria-label={`Skills of ${p.sub}`}>
                          Skills
                        </Link>
                      </Button>
                      {!p.disabled && <NewPassword userId={p.id} username={p.sub} />}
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

function Finished({ exercises }: { exercises: Player['exercises'] }) {
  return (
    <details className="text-xs text-muted-foreground">
      <summary className="cursor-pointer">{exercises.length} finished</summary>
      <ul className="mt-1 space-y-1">
        {exercises.map((e) => (
          <li key={e.drill_id}>
            <Link to={`/players?drill=${e.drill_id}`} className="underline underline-offset-2">
              {e.title}
            </Link>
          </li>
        ))}
      </ul>
    </details>
  );
}
