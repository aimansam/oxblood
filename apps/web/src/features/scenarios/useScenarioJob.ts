import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef } from 'react';
import { toast } from 'sonner';
import { errorText } from '@/api/errors';
import { isRunning, scenarioInstallApi, type ScenarioJob } from './install';

const KEY = ['scenario-jobs'];

/** The job to show, given what was shown before and what the server lists now. */
export function followJob(shown: ScenarioJob | null | undefined, listed: ScenarioJob[]): ScenarioJob | null {
  const running = listed.find(isRunning);
  if (running) return running;
  if (!shown) return null;
  const latest = listed.find((j) => j.job_id === shown.job_id);
  if (latest) return latest;
  // The server forgets its jobs when it restarts.
  return isRunning(shown) ? { ...shown, status: 'error', message: 'The server restarted before this finished. Check its state and start it again.' } : shown;
}

/** Follow the install or uninstall that is running, whoever started it, also after a reload. */
export function useScenarioJob(enabled: boolean) {
  const qc = useQueryClient();
  const told = useRef<string | null>(null);
  const { data: job = null } = useQuery({
    queryKey: KEY,
    queryFn: async () => followJob(qc.getQueryData<ScenarioJob | null>(KEY), await scenarioInstallApi.jobs()),
    enabled,
    staleTime: 0,
    refetchInterval: (q) => (isRunning(q.state.data) ? 2_000 : 15_000),
  });
  const running = isRunning(job);

  useEffect(() => {
    if (!job) return;
    if (isRunning(job)) {
      told.current = job.job_id;
      return;
    }
    if (told.current !== job.job_id) return; // it ended before this page was opened
    told.current = null;
    if (job.status === 'error') toast.error(job.message || 'It could not be finished.');
    else if (job.warnings?.length) toast.warning(job.message);
    else toast.success(job.message);
    void qc.invalidateQueries({ queryKey: ['scenarios'] });
  }, [job, qc]);

  const start = async (name: string, title: string, action: 'install' | 'uninstall') => {
    try {
      const { job_id } = await scenarioInstallApi.start(name, action);
      await qc.cancelQueries({ queryKey: KEY }); // an answer from before the start would hide it
      qc.setQueryData<ScenarioJob | null>(KEY, { job_id, scenario: name, title, action, status: 'pending', message: 'Starting…' });
    } catch (e) {
      toast.error(errorText(e));
      void qc.invalidateQueries({ queryKey: ['scenarios', 'installable'] });
    }
    void qc.invalidateQueries({ queryKey: KEY });
  };

  return { job, running, start };
}
