/**
 * Access token storage.
 *
 * The token lives in `sessionStorage`: it is cleared when the tab closes and is not shared
 * between tabs, which limits how long a stolen or forgotten session stays usable.
 * `localStorage` would survive restarts, but the dashboard is an operator console where
 * signing in again is cheap. Neither storage is safe against XSS, so the token is short-lived.
 */

const STORAGE_KEY = "telemetry.token";

interface StoredToken {
  token: string;
  /** Expiration instant, in milliseconds since the epoch. */
  expiresAt: number;
}

type Listener = () => void;

const listeners = new Set<Listener>();

function notify(): void {
  for (const listener of [...listeners]) {
    listener();
  }
}

function read(): StoredToken | null {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY);
    if (raw === null) return null;
    const value: unknown = JSON.parse(raw);
    if (
      typeof value === "object" &&
      value !== null &&
      typeof (value as StoredToken).token === "string" &&
      typeof (value as StoredToken).expiresAt === "number"
    ) {
      return value as StoredToken;
    }
  } catch {
    // Unavailable storage or corrupt content: treated as no token.
  }
  return null;
}

/** Return the token, or null when there is none or it has expired (an expired token is removed). */
export function getToken(now: number = Date.now()): string | null {
  const stored = read();
  if (stored === null) return null;
  if (now >= stored.expiresAt) {
    clearToken();
    return null;
  }
  return stored.token;
}

/** Store a token that expires `expiresIn` seconds from now. */
export function setToken(token: string, expiresIn: number, now: number = Date.now()): void {
  const stored: StoredToken = { token, expiresAt: now + expiresIn * 1000 };
  try {
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(stored));
  } catch {
    // Storage full or blocked: the session lasts until the page reloads.
  }
}

/** Remove the token and notify the listeners, if there was one. */
export function clearToken(): void {
  let had = false;
  try {
    had = sessionStorage.getItem(STORAGE_KEY) !== null;
    sessionStorage.removeItem(STORAGE_KEY);
  } catch {
    // Nothing to clear.
  }
  if (had) notify();
}

/** Call `listener` whenever the token is cleared (logout, expiration or 401). Returns the unsubscribe function. */
export function onTokenCleared(listener: Listener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}
