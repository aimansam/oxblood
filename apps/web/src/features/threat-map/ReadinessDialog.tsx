import { useQuery } from '@tanstack/react-query';
import { api, unwrap } from '@/api/client';
import { errorText } from '@/api/errors';
import { Button } from '@/components/ui/button';
import { Dialog, DialogBody, DialogContent, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';

const STATE: Record<string, string> = { ready: 'Passed', starting: 'Waiting' };

export function ReadinessDialog({ drillId, open, onOpenChange }: { drillId: number; open: boolean; onOpenChange: (o: boolean) => void }) {
  const q = useQuery({ queryKey: ['range-health', drillId], enabled: open, queryFn: async () => unwrap(await api.GET('/api/v2/drills/{drill_id}/range-health', { params: { path: { drill_id: drillId } } })), staleTime: 0 });
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent aria-describedby={undefined}>
        <DialogHeader><DialogTitle>Range checks</DialogTitle></DialogHeader>
        <DialogBody>
          {q.isLoading || q.isFetching ? <p className="text-muted-foreground">Checking range…</p> : q.isError ? <p className="text-danger">{errorText(q.error, 'The checks could not be read.')}</p> : (
            <>
              <p className="mb-3 text-muted-foreground">{q.data?.summary}</p>
              <ul className="divide-y divide-border">
                {(q.data?.checks ?? []).map((c, i) => (
                  <li key={i} className="py-2">
                    <div className="flex justify-between gap-3"><strong>{c.label}</strong><span className={c.state === 'ready' ? 'text-success' : 'shrink-0 rounded bg-warning/20 px-1.5 font-semibold'}>{STATE[c.state] ?? 'Needs attention'}{c.required ? '' : ' (optional)'}</span></div>
                    {c.detail && <p className="text-xs text-muted-foreground">{c.detail}</p>}
                  </li>
                ))}
              </ul>
            </>
          )}
        </DialogBody>
        <DialogFooter><Button variant="outline" onClick={() => q.refetch()}>Check again</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
