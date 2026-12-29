/**
 * Turn an API error body into one readable line. Mirrors the legacy portal's
 * `_errorFromResponse` (the retired classic portal's api.js): FastAPI validation errors are
 * an array of {msg}, domain errors are a string or {message}.
 */
export function formatApiError(status: number, body: unknown): string {
  let detail = '';
  if (body && typeof body === 'object') {
    const b = body as { detail?: unknown; message?: unknown };
    if (Array.isArray(b.detail)) {
      detail = b.detail
        .map((item) => (item && typeof item === 'object' && 'msg' in item ? String((item as { msg: unknown }).msg) : JSON.stringify(item)))
        .join('; ');
    } else if (b.detail && typeof b.detail === 'object') {
      const d = b.detail as { message?: unknown };
      detail = d.message ? String(d.message) : JSON.stringify(b.detail);
    } else if (b.detail) {
      detail = String(b.detail);
    } else if (b.message) {
      detail = String(b.message);
    }
  } else if (typeof body === 'string') {
    detail = body;
  }
  return `API error: ${status}${detail ? ` ${detail}` : ''}`;
}

export class ApiError extends Error {
  /** What the server put in `detail`, for errors that carry more than a sentence. */
  readonly detail: unknown;

  constructor(
    public status: number,
    body: unknown,
  ) {
    super(formatApiError(status, body));
    this.name = 'ApiError';
    this.detail = body && typeof body === 'object' ? (body as { detail?: unknown }).detail : undefined;
  }
}

/** The reason alone, without the "API error: 409" in front, for messages people read. */
export function errorText(err: unknown, fallback = 'Request failed'): string {
  if (!(err instanceof Error)) return fallback;
  // What Chrome, Firefox and Safari say when there was no answer at all.
  if (/^(Failed to fetch|NetworkError when|Load failed)/.test(err.message)) return 'The server could not be reached.';
  const reason = err.message.replace(/^API error: \d+ ?/, '');
  if (reason) return reason;
  return err instanceof ApiError && err.status >= 500 ? 'The server had a problem. Try again in a moment.' : fallback;
}

/** The exercise that holds the shared range, when that is why the server refused. */
export function busyDrillId(err: unknown): number | null {
  const detail = err instanceof ApiError ? (err.detail as { code?: unknown; drill_id?: unknown } | null | undefined) : null;
  return detail && typeof detail === 'object' && detail.code === 'environment_busy' && typeof detail.drill_id === 'number' ? detail.drill_id : null;
}
