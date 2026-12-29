import { describe, expect, it } from 'vitest';
import { filterPlayers, type Player, splitExercises } from './allPlayers';

const player = (sub: string, role: string, exercises: Player['exercises'] = []): Player => ({ id: sub.length, sub, role, disabled: false, last_login_at: null, exercises });
const amy = player('amy', 'blue');
const zed = player('zed', 'red', [
  { drill_id: 2, title: 'Friday drill', status: 'scheduled', side: 'red', team: 'Falcons' },
  { drill_id: 1, title: 'Old drill', status: 'completed', side: 'red', team: null },
]);

describe('all players', () => {
  it('filters by side, name, team and exercise', () => {
    expect(filterPlayers([amy, zed], '', 'all')).toEqual([amy, zed]);
    expect(filterPlayers([amy, zed], '', 'blue')).toEqual([amy]);
    expect(filterPlayers([amy, zed], ' ZED ', 'all')).toEqual([zed]);
    expect(filterPlayers([amy, zed], 'falcon', 'all')).toEqual([zed]);
    expect(filterPlayers([amy, zed], 'friday', 'blue')).toEqual([]);
  });

  it('separates current exercises from finished ones', () => {
    expect(splitExercises(zed)).toEqual({ current: [zed.exercises[0]], past: [zed.exercises[1]] });
    expect(splitExercises(amy)).toEqual({ current: [], past: [] });
  });
});
