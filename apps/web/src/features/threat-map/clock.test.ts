import { expect, it } from 'vitest';
import { readClock } from './clock';

const at = 1_000_000;

it('carries on from the server count while the exercise runs', () => {
  expect(readClock({ played_seconds: 60, limit_seconds: 3600, running: true }, at, at + 5000)).toEqual({ played: 65, left: 3535 });
});

it('stands still in a pause and after the end', () => {
  expect(readClock({ played_seconds: 60, limit_seconds: 3600, running: false }, at, at + 90_000)).toEqual({ played: 60, left: 3540 });
});

it('never shows less than no time left, and copes without a limit or a start', () => {
  expect(readClock({ played_seconds: 3599, limit_seconds: 3600, running: true }, at, at + 9000)?.left).toBe(0);
  expect(readClock({ played_seconds: 5, limit_seconds: null, running: true }, at, at)?.left).toBeNull();
  expect(readClock(null, at, at)).toBeNull();
});
