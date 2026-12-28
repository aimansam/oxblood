import type { ExerciseClock } from './map/types';

/** The exercise's own clock now: the server's count, carried on since it arrived while it is ticking. */
export function readClock(clock: ExerciseClock | null | undefined, receivedAt: number, now: number): { played: number; left: number | null } | null {
  if (!clock) return null;
  const played = clock.played_seconds + (clock.running ? Math.max(0, (now - receivedAt) / 1000) : 0);
  return { played, left: clock.limit_seconds == null ? null : Math.max(0, clock.limit_seconds - played) };
}
