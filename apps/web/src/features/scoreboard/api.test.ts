import { expect, it } from 'vitest';
import { hasResult, rankEntries } from './api';

it('uses the rank and name of the server, else the position and the id', () => {
  const rows = rankEntries([
    { rank: 3, user_id: 1, username: 'ana', side: 'red', total_points: 1, flags_captured: 0 },
    { user_id: 2, total_points: 0, flags_captured: 0 },
  ]);
  expect(rows.map((r) => [r.rank, r.name])).toEqual([[3, 'ana'], [2, 'User 2']]);
});

it('counts a flag without points as a result', () => {
  expect([{ total_points: 0, flags_captured: 1 }, { total_points: 5, flags_captured: 0 }, { total_points: 0, flags_captured: 0 }].map(hasResult)).toEqual([true, true, false]);
});
