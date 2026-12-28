import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { toast } from 'sonner';
import { drillsApi } from '@/api/drills';
import type { Drill } from '@/api/types';
import { availableActions } from './actions';
import { startBlockers, useStartChecks } from './startChecks';
import { useRefusal } from './useRefusal';

/** Running one exercise: what can be done now, why Start would be refused, and doing it. */
export function useLifecycle(drill: Drill) {
  const queryClient = useQueryClient();
  const refused = useRefusal(drill.id);
  const [busy, setBusy] = useState<string | null>(null);
  const actions = availableActions(drill);
  // Why Start would be refused: the range checks the server enforces, shown before the click.
  const health = useStartChecks(drill.id, actions.start);
  const blockers = actions.start ? startBlockers(health.data?.checks) : [];

  const refresh = () =>
    Promise.all(
      [['drills'], ['drill-status', drill.id], ['environment-lock'], ['threat-map', drill.id], ['timeline', drill.id], ['range-health', drill.id]].map((queryKey) => queryClient.invalidateQueries({ queryKey })),
    );

  const run = async (key: string, label: string, fn: () => Promise<unknown>) => {
    setBusy(key);
    try {
      await fn();
      toast.success(label);
      await refresh();
    } catch (err) {
      refused(err);
    } finally {
      setBusy(null);
    }
  };

  // Start re-reads the checks first, so a roster fixed a moment ago is not held back by a stale list.
  const start = async () => {
    const fresh = await health.refetch();
    const unmet = startBlockers(fresh.data?.checks);
    if (unmet.length > 0) {
      toast.error(`Cannot start yet: ${unmet.map((c) => c.detail || c.label).join(' ')}`);
      return;
    }
    await run('start', 'Exercise started', () => drillsApi.start(drill.id));
  };

  // Stopping can succeed while removing the machines fails, and then the range stays taken.
  const stop = async (key: 'stop' | 'cleanup', done: string) => {
    setBusy(key);
    try {
      const { cleanup_status } = await drillsApi.stop(drill.id);
      if (cleanup_status === 'failed') toast.error('Its machines could not be removed. Check Proxmox, then clean up again.');
      else toast.success(done);
    } catch (err) {
      refused(err);
    } finally {
      await refresh();
      setBusy(null);
    }
  };

  return { actions, blockers, busy, refresh, run, start, stop };
}
