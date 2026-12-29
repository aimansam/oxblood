/** Pure helpers for work skills: the words and choices the screens share. */
import type { Tone } from '@/components/StatusChip';
import type { Position, Trains } from './api';

export type SkillState = 'shown' | 'team' | 'open';

const count = (n: number, one: string) => `${n} ${n === 1 ? one : `${one}s`}`;

/** For the player who reads it, and for the teacher. No grades: NICE has none. */
export const STATES: Record<SkillState, { mine: string; theirs: string; tone: Tone }> = {
  shown: { mine: 'Shown by you', theirs: 'Shown', tone: 'success' },
  team: { mine: 'Shown by your team', theirs: 'By the team', tone: 'info' },
  open: { mine: 'Not yet', theirs: 'Not yet', tone: 'neutral' },
};

/** "Trains 2 tasks and 3 skills of Vulnerability Analysis." Null when nothing in it is recorded. */
export function trainsText(trains: Trains[] | undefined): string | null {
  if (!trains?.length) return null;
  const parts = trains.map((t) => `${[t.tasks && count(t.tasks, 'task'), t.skills && count(t.skills, 'skill')].filter(Boolean).join(' and ')} of ${t.job}`);
  return `Trains ${parts.join(', and ')}.`;
}

export interface Choice {
  /** Position ids, joined by a comma. Empty: none. */
  value: string;
  label: string;
}

/** What can be chosen for one side: nothing, one position, or all of them for a player on their own. The captain already has one. */
export function choicesFor(positions: Position[], side: string, captain = false): Choice[] {
  const always = captain && positions.find((p) => p.side === side && p.captain)?.name;
  const free = positions.filter((p) => p.side === side && !p.captain);
  return [{ value: '', label: always || 'No position' }, ...free.map((p) => ({ value: p.id, label: p.name })), ...(free.length > 1 ? [{ value: free.map((p) => p.id).join(','), label: free.map((p) => p.name).join(' and ') }] : [])];
}

/** The positions of one side out of all a player has, as a choice value. */
export const chosenFor = (positions: Position[], side: string, held: string[]) =>
  positions
    .filter((p) => p.side === side && !p.captain && held.includes(p.id))
    .map((p) => p.id)
    .join(',');

/** Swap the choice of one side and keep the other side's. */
export const withChoice = (positions: Position[], side: string, held: string[], value: string) => [...held.filter((id) => positions.find((p) => p.id === id)?.side !== side), ...value.split(',').filter(Boolean)];
