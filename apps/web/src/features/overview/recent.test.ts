import { describe, expect, it } from 'vitest';
import type { Drill } from '@/api/types';
import { countDrills, headline, recentDrills } from './recent';

const make = (id: number, status: string, extra: Partial<Drill> = {}): Drill => ({ id, title: `Drill ${id}`, drill_type: 'individual', status, created_at: `2026-12-0${id}T08:00:00`, ...extra });
const stuck = make(2, 'cancelled', { environment_config: { provision_run_id: 9, cleanup_status: 'failed' } });

describe('recentDrills', () => {
  it('keeps the live exercise and one that blocks the range on top, however old', () => {
    const list = [make(1, 'active'), stuck, make(3, 'scheduled'), make(4, 'completed'), make(5, 'scheduled'), make(6, 'scheduled')];
    expect(recentDrills(list, 4).map((d) => d.id)).toEqual([1, 2, 6, 5]);
  });
  it('orders the rest by when they last changed, not by when they were created', () => {
    const list = [make(1, 'completed', { actual_start_at: '2026-12-08T08:00:00', actual_end_at: '2026-12-08T10:00:00' }), make(5, 'scheduled')];
    expect(recentDrills(list, 5).map((d) => d.id)).toEqual([1, 5]);
  });
});

describe('countDrills', () => {
  it('counts a paused exercise as live', () => {
    expect(countDrills([make(1, 'paused'), make(3, 'scheduled'), make(4, 'completed'), stuck])).toEqual({ live: 1, paused: 1, scheduled: 1, completed: 1 });
  });
});

describe('headline', () => {
  it('says what the exercise is', () => {
    expect(headline(undefined)).toBe('Next exercise');
    expect(headline(make(1, 'scheduled'))).toBe('Next exercise');
    expect(headline(make(1, 'active'))).toBe('Live exercise');
    expect(headline(make(1, 'paused'))).toBe('Paused exercise');
    expect(headline(stuck)).toBe('Needs cleanup');
    expect(headline(make(1, 'completed', { environment_config: { provision_run_id: 9, cleanup_status: 'stopping' } }))).toBe('Cleaning up');
  });
});
