import { describe, expect, it } from 'vitest';
import type { ReportRow, Result } from './api';
import { durationText, headline, momentTime, period, searchReports, shortResult } from './summary';

const result = (over: Partial<Result> = {}): Result => ({ kind: 'team', winner: 'Alpha', points: 92, second: 'Bravo', second_points: 50, ...over });

describe('durationText', () => {
  it('reads as minutes, then hours', () => {
    expect(durationText(42 * 60)).toBe('42 min');
    expect(durationText(65 * 60)).toBe('1 h 05 min');
    expect(durationText(12)).toBe('under 1 min');
    expect(durationText(0)).toBe('0 min');
  });
  it('is a dash when it is not known', () => {
    for (const value of [null, undefined, -5]) expect(durationText(value)).toBe('—');
  });
});

it('names the day once', () => {
  const [start, end, next] = ['2026-12-29T12:00:00Z', '2026-12-29T12:30:00Z', '2026-12-31T12:00:00Z'];
  expect(period(start, end).match(/2026/g)).toHaveLength(1);
  expect(period(start, next).match(/2026/g)).toHaveLength(2);
  expect(momentTime(end, start)).not.toMatch(/2026/);
  expect(momentTime(next, start)).toMatch(/2026/);
});

describe('the result in words', () => {
  it.each([
    [result(), 'Alpha won with 92 points, 42 ahead of Bravo.', 'Alpha won', '92 to 50 points'],
    [result({ second_points: 92 }), 'Alpha won with 92 points. Bravo has as many, but got there later.', 'Alpha won', '92 to 92 points'],
    [result({ kind: 'side', winner: 'red', second: 'blue', second_points: 0 }), 'Red won with 92 points, 92 ahead of Blue.', 'Red won', '92 to 0 points'],
    [result({ winner: null, second_points: 92 }), 'It ended level at 92 points.', 'Ended level', '92 to 92 points'],
    [result({ kind: 'player', winner: 'ana', points: 1, second: null, second_points: null }), 'ana won with 1 point.', 'ana won', '1 point'],
    [null, 'Nobody scored.', 'Nobody scored', ''],
  ])('%#', (given, long, who, points) => {
    expect(headline(given)).toBe(long);
    expect(shortResult(given)).toEqual({ who, points });
  });
});

it('finds a report by exercise, organization, winner or number', () => {
  const rows = [
    { id: 5, title: 'National Cup', organization: 'Bank Harimau', result: result() },
    { id: 50, title: 'Training', organization: null, result: null },
  ] as ReportRow[];
  const ids = (q: string) => searchReports(rows, q).map((r) => r.id);
  expect(ids(' ')).toEqual([5, 50]);
  expect([ids('cup'), ids('harimau'), ids('ALPHA'), ids('5'), ids('zzz')]).toEqual([[5], [5], [5], [5], []]);
});
