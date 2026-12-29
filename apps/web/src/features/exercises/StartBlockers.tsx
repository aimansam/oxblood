import { Link } from 'react-router-dom';
import { Button } from '@/components/ui/button';
import { ROSTER_CHECK, type RangeCheck } from './startChecks';

/** What has to be fixed before Start works, with the way to it. */
export function StartBlockers({ drillId, blockers }: { drillId: number; blockers: RangeCheck[] }) {
  if (blockers.length === 0) return null;
  return (
    <div role="status" className="space-y-2 rounded-md border border-warning/40 bg-warning/10 p-2 text-xs">
      <div className="font-semibold">Start will be refused until:</div>
      <ul className="list-disc pl-4">
        {blockers.map((c) => (
          <li key={c.id ?? c.label}>{c.detail || c.label}</li>
        ))}
      </ul>
      {blockers.some((c) => c.id === ROSTER_CHECK) && (
        <Button size="sm" variant="outline" asChild>
          <Link to={`/players?drill=${drillId}&add=1`}>Add players</Link>
        </Button>
      )}
    </div>
  );
}
