import { describe, expect, it } from 'vitest';
import type { Drill } from '@/api/types';
import { boardDrill, progress, sideTotals } from './summary';

const drill = (id: number, status: string, actual_end_at: string | null = null) => ({ id, status, actual_end_at }) as unknown as Drill;

describe('boardDrill', () => {
  const list = [drill(6, 'scheduled'), drill(5, 'completed', '2026-12-01T10:00:00Z'), drill(4, 'completed', '2026-12-20T10:00:00Z'), drill(3, 'paused'), drill(2, 'active')];
  it('prefers what runs, then the last result, then the next exercise', () => {
    expect(boardDrill(list)?.id).toBe(2);
    expect(boardDrill(list.slice(0, 4))?.id).toBe(3);
    expect(boardDrill(list.slice(0, 3))?.id).toBe(4);
    expect(boardDrill(list.slice(0, 1))?.id).toBe(6);
    expect(boardDrill([])).toBeUndefined();
  });
});

describe('progress', () => {
  const rounds = (...status: string[]) => status.map((s, i) => ({ name: `Round ${i + 1}`, status: s }));
  it.each([
    ['active', rounds('active', 'pending'), 'Round 1 of 2'],
    ['active', rounds('pending', 'pending'), 'Round 1 has not started'],
    ['paused', rounds('finished', 'pending'), 'Round 2 of 2 is next'],
    ['active', rounds('finished', 'finished'), 'All rounds are played'],
    ['active', [], ''],
    ['scheduled', rounds('pending'), 'Not started yet'],
    ['completed', rounds('finished'), 'Final result'],
  ])('%s %j', (status, list, words) => {
    expect(progress(status, list)).toBe(words);
  });
});

it('adds up the sides', () => {
  const rows = [{ side: 'red', total_points: 100 }, { side: 'blue', total_points: 25 }, { side: 'red', total_points: 0 }, { side: null, total_points: 7 }];
  expect(sideTotals(rows)).toEqual([{ side: 'red', players: 2, points: 100 }, { side: 'blue', players: 1, points: 25 }]);
});
