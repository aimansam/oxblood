import { ApiError } from './errors';
import { getToken, setToken } from './token';

/**
 * Plain JSON helper for endpoints that do not declare a response model yet
 * (see apps/web/README.md). Callers state the shape they expect; prefer the typed
 * `api` client once an endpoint has a `response_model`.
 */
async function send(method: string, path: string, body?: unknown): Promise<Response> {
  const headers: Record<string, string> = { Accept: 'application/json' };
  const token = getToken();
  if (token) headers['X-Oxblood-Token'] = token;
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  const response = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  if (response.status === 401) {
    setToken(null);
    window.dispatchEvent(new Event('oxblood:unauthorized'));
  }
  if (!response.ok) throw new ApiError(response.status, await parse(response));
  return response;
}

async function parse(response: Response): Promise<unknown> {
  const text = await response.text();
  try {
    return text ? JSON.parse(text) : undefined;
  } catch {
    return text;
  }
}

const request = async <T>(method: string, path: string, body?: unknown) => (await parse(await send(method, path, body))) as T;

export const http = {
  get: <T>(path: string) => request<T>('GET', path),
  post: <T>(path: string, body?: unknown) => request<T>('POST', path, body ?? {}),
  put: <T>(path: string, body?: unknown) => request<T>('PUT', path, body ?? {}),
  patch: <T>(path: string, body?: unknown) => request<T>('PATCH', path, body ?? {}),
  delete: <T>(path: string) => request<T>('DELETE', path),
  /** A file instead of JSON. */
  file: async (path: string): Promise<Blob> => (await send('GET', path)).blob(),
};
