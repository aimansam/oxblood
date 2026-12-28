import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { toast } from 'sonner';
import { drillsApi } from '@/api/drills';
import { errorText } from '@/api/errors';
import type { Drill } from '@/api/types';
import { Button } from '@/components/ui/button';
import { Dialog, DialogBody, DialogContent, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Field, Textarea } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import { MAX_PARTICIPANTS, validateDetails } from '../wizard/readiness';

export function EditDrillDialog({ drill, onClose }: { drill: Drill; onClose: () => void }) {
  const queryClient = useQueryClient();
  const [f, setF] = useState({
    title: drill.title,
    description: drill.description ?? '',
    duration: drill.duration_limit_minutes ? String(drill.duration_limit_minutes) : '',
    maxParticipants: drill.max_participants ? String(drill.max_participants) : '',
  });
  const [busy, setBusy] = useState(false);
  const errors = validateDetails(f);
  if (!f.maxParticipants) errors.maxParticipants = `Enter 1 to ${MAX_PARTICIPANTS} participants`;
  const set = (k: keyof typeof f, v: string) => setF((s) => ({ ...s, [k]: v }));

  const save = async () => {
    setBusy(true);
    try {
      await drillsApi.update(drill.id, {
        title: f.title.trim(),
        description: f.description.trim() || null,
        duration_limit_minutes: f.duration ? Number(f.duration) : null,
        max_participants: Number(f.maxParticipants),
      });
      toast.success('Changes saved');
      await queryClient.invalidateQueries({ queryKey: ['drills'] });
      onClose();
    } catch (err) {
      toast.error(errorText(err, 'Could not save'));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open onOpenChange={(o) => !o && !busy && onClose()}>
      <DialogContent aria-describedby={undefined}>
        <DialogHeader>
          <DialogTitle>Edit exercise</DialogTitle>
        </DialogHeader>
        <DialogBody className="space-y-4">
          <Field label="Title" error={errors.title}>
            <Input value={f.title} onChange={(e) => set('title', e.target.value)} />
          </Field>
          <div className="grid grid-cols-2 gap-4">
            <Field label="Duration (minutes)" error={errors.duration} hint="Empty: no time limit">
              <Input type="number" min={1} value={f.duration} onChange={(e) => set('duration', e.target.value)} />
            </Field>
            <Field label="Max participants" error={errors.maxParticipants} hint={`1 to ${MAX_PARTICIPANTS}`}>
              <Input type="number" min={1} max={MAX_PARTICIPANTS} value={f.maxParticipants} onChange={(e) => set('maxParticipants', e.target.value)} />
            </Field>
          </div>
          <Field label="Description">
            <Textarea value={f.description} onChange={(e) => set('description', e.target.value)} />
          </Field>
        </DialogBody>
        <DialogFooter>
          <Button variant="outline" onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          <Button onClick={save} disabled={busy || Object.keys(errors).length > 0}>
            {busy ? 'Saving…' : 'Save changes'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
