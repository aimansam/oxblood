import { useSyncExternalStore } from 'react';
import { onTokenGone } from '@/api/token';
import type { CreatedPlayer } from '../teams/api';

interface Batch {
  players: CreatedPlayer[];
  /** Copied or downloaded since the last account was added. */
  saved: boolean;
}

/**
 * New passwords come from the server once. They are kept here, in memory only, so that opening another
 * exercise or page does not lose them. They go with Done, a sign-out, a reload or closing the tab; the
 * browser asks before the last two while some are not saved.
 */
let batches: ReadonlyMap<number, Batch> = new Map();
const listeners = new Set<() => void>();

const askFirst = (event: BeforeUnloadEvent) => event.preventDefault();

function change(update: (next: Map<number, Batch>) => void) {
  const next = new Map(batches);
  update(next);
  batches = next;
  if ([...next.values()].some((b) => !b.saved)) window.addEventListener('beforeunload', askFirst);
  else window.removeEventListener('beforeunload', askFirst);
  listeners.forEach((notify) => notify());
}

export const newPasswords = {
  /** A second batch joins the first instead of replacing it. */
  add: (drillId: number, players: CreatedPlayer[]) => change((next) => next.set(drillId, { players: [...(next.get(drillId)?.players ?? []), ...players], saved: false })),
  markSaved: (drillId: number) =>
    change((next) => {
      const batch = next.get(drillId);
      if (batch) next.set(drillId, { ...batch, saved: true });
    }),
  done: (drillId: number) => change((next) => next.delete(drillId)),
  /** A player got another password: the one on the list would no longer work. */
  replace: (username: string, password: string) =>
    change((next) => {
      for (const [id, batch] of next) {
        if (batch.players.some((p) => p.username === username)) next.set(id, { players: batch.players.map((p) => (p.username === username ? { ...p, password, must_change_password: true } : p)), saved: false });
      }
    }),
  clear: () => change((next) => next.clear()),
};

onTokenGone(newPasswords.clear);

const subscribe = (notify: () => void) => {
  listeners.add(notify);
  return () => void listeners.delete(notify);
};

export const useNewPasswords = () => useSyncExternalStore(subscribe, () => batches);

const NONE: CreatedPlayer[] = [];
export function useNewPasswordsOf(drillId: number) {
  const batch = useNewPasswords().get(drillId);
  return { players: batch?.players ?? NONE, unsaved: batch && !batch.saved ? batch.players.length : 0 };
}
