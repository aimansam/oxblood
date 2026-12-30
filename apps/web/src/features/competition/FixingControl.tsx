import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { api, unwrap } from '@/api/client';
import { errorText } from '@/api/errors';
import { Button } from '@/components/ui/button';
import { formatWhen } from '@/lib/utils';

/** Whether Blue may repair things yet, and the operator's button to open it early. Nothing where there is nothing to fix. */
export function FixingControl({ drillId }: { drillId: number }) {
  const qc = useQueryClient();
  const params = { params: { path: { drill_id: drillId } } };
  const { data } = useQuery({
    queryKey: ['fixing', drillId],
    refetchInterval: 15_000,
    queryFn: async () => unwrap(await api.GET('/api/v2/drills/{drill_id}/fixes/opening', params)),
  });
  const open = useMutation({
    mutationFn: async () => unwrap(await api.POST('/api/v2/drills/{drill_id}/fixes/open', params)),
    onSuccess: () => toast.success('Blue can fix things now'),
    onError: (e) => toast.error(errorText(e)),
    onSettled: () => qc.invalidateQueries({ queryKey: ['fixing', drillId] }),
  });
  if (!data?.applies) return null;
  const waiting = !data.open && data.opens_at;
  return (
    <section aria-label="Blue fixing" className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-card p-3 text-sm">
      <p>
        <b className="font-semibold">Blue fixing</b>{' '}
        <span className="text-muted-foreground">{data.open ? 'is open.' : waiting ? `opens at ${formatWhen(data.opens_at, { timeStyle: 'short' })}.` : 'opens 30 minutes into each round.'}</span>
      </p>
      {waiting && (
        <Button size="sm" variant="outline" disabled={open.isPending} onClick={() => open.mutate()}>
          Open fixing now
        </Button>
      )}
    </section>
  );
}
