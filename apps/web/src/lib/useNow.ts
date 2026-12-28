import { useEffect, useState } from 'react';

/** A clock that re-renders every `ms` (for timers on screen). */
export function useNow(ms = 1000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), ms);
    return () => clearInterval(id);
  }, [ms]);
  return now;
}

/** 75 -> "01:15", 3675 -> "1:01:15". */
export function formatSeconds(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds));
  const h = Math.floor(total / 3600);
  const m = String(Math.floor((total % 3600) / 60)).padStart(2, '0');
  const s = String(total % 60).padStart(2, '0');
  return h > 0 ? `${h}:${m}:${s}` : `${m}:${s}`;
}

export function formatElapsed(fromIso: string | null | undefined, now: number): string {
  return fromIso ? formatSeconds((now - new Date(fromIso).getTime()) / 1000) : '--:--';
}
