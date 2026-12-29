import { describe, expect, it } from 'vitest';
import { ApiError, busyDrillId, errorText, formatApiError } from './errors';

describe('formatApiError', () => {
  it('uses a string detail', () => {
    expect(formatApiError(401, { detail: 'invalid credentials' })).toBe('API error: 401 invalid credentials');
  });
  it('joins FastAPI validation messages', () => {
    expect(formatApiError(422, { detail: [{ msg: 'Field required' }, { msg: 'too short' }] })).toBe('API error: 422 Field required; too short');
  });
  it('prefers detail.message for domain errors', () => {
    expect(formatApiError(409, { detail: { code: 'x', message: 'Range already prepared' } })).toBe('API error: 409 Range already prepared');
  });
  it('falls back to message, then to status only', () => {
    expect(formatApiError(500, { message: 'boom' })).toBe('API error: 500 boom');
    expect(formatApiError(502, undefined)).toBe('API error: 502');
  });
});

describe('errorText', () => {
  it('is the reason without the status in front', () => {
    expect(errorText(new ApiError(409, { detail: 'Range already prepared' }))).toBe('Range already prepared');
    expect(errorText(new Error('offline'))).toBe('offline');
    expect(errorText('?', 'Could not save')).toBe('Could not save');
  });
  it('never shows a bare status', () => {
    expect(errorText(new ApiError(503, undefined))).toBe('The server had a problem. Try again in a moment.');
    expect(errorText(new ApiError(404, undefined), 'Could not save')).toBe('Could not save');
  });
});

it('says plainly that there was no answer at all', () => {
  expect(errorText(new TypeError('Failed to fetch'))).toBe('The server could not be reached.');
  expect(errorText(new TypeError('x is not a function'))).toBe('x is not a function');
});

describe('busyDrillId', () => {
  it('names the exercise that holds the range, and nothing else', () => {
    expect(busyDrillId(new ApiError(409, { detail: { code: 'environment_busy', message: 'x', drill_id: 7 } }))).toBe(7);
    expect(busyDrillId(new ApiError(409, { detail: { code: 'range_not_ready', drill_id: 7 } }))).toBeNull();
    expect(busyDrillId(new ApiError(409, { detail: 'busy' }))).toBeNull();
    expect(busyDrillId(new Error('offline'))).toBeNull();
  });
});
