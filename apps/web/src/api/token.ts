// Same storage key and header as the classic portal (the retired classic portal's auth.js), so one
// sign-in works in both UIs.
const TOKEN_KEY = 'oxblood_token';

export function getToken(): string {
  try {
    return localStorage.getItem(TOKEN_KEY) ?? '';
  } catch {
    return '';
  }
}

const goneListeners: (() => void)[] = [];
/** Called when the user is signed out, for anything in memory the next person must not see. */
export const onTokenGone = (listener: () => void) => void goneListeners.push(listener);

export function setToken(token: string | null): void {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);
  } catch {
    /* storage unavailable (private mode): the session just won't persist */
  }
  if (!token) goneListeners.forEach((listener) => listener());
}
