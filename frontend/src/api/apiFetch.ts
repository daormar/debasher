// Every client of the backend sends its requests through apiFetch, which adds
// the token of the backend to each one (`Authorization: Bearer <token>`): the
// backend refuses every request to its API without it. The token comes from a
// token source: in the browser, the local storage, where the page keeps the
// token that the address it was opened with brought (`#token=...`); under the
// MCP server, which runs the same clients under Node.js, the token file.

const TOKEN_KEY = "debasher_token";

export type TokenSource = () => string | null;

// The token of a tab whose browser refuses the local storage: the tab then
// works alone, and another tab needs the address with the token again.
let tokenInMemory: string | null = null;

// Takes nothing; returns the token kept in the local storage, else the one in
// the memory of the tab, or null.
function readStoredToken(): string | null {
  try {
    return window.localStorage.getItem(TOKEN_KEY) ?? tokenInMemory;
  } catch {
    return tokenInMemory;
  }
}

// Takes a token; returns nothing. Keeps the token in the memory of the tab
// and, where the browser allows it, in the local storage.
function keepToken(token: string): void {
  tokenInMemory = token;
  try {
    window.localStorage.setItem(TOKEN_KEY, token);
  } catch {
    // Kept in memory only.
  }
}

let tokenSource: TokenSource = () => (typeof window === "undefined" ? null : readStoredToken());

// Takes a token source; returns nothing. Makes apiFetch take its token from
// that source (the token file, under the MCP server).
export function setTokenSource(source: TokenSource): void {
  tokenSource = source;
}

// Returns true when the token source gives a token.
export function hasToken(): boolean {
  return tokenSource() !== null;
}

/**
 * Takes the location and the history of the page; returns true when the
 * address brought a token in its fragment (`#token=...`). Keeps that token
 * and takes the fragment out of the address.
 */
export function takeTokenFromAddress(
  location: Pick<Location, "hash" | "pathname" | "search"> = window.location,
  history: Pick<History, "replaceState" | "state"> = window.history,
): boolean {
  const token = new URLSearchParams(location.hash.slice(1)).get("token");
  if (!token) {
    return false;
  }
  keepToken(token);
  // The token stays neither in the address bar, nor in the history, nor in a
  // link copied from it; the browser never sends the fragment to the server.
  history.replaceState(history.state, "", location.pathname + location.search);
  return true;
}

// Whether the backend refused the token of this tab (or the tab has none):
// the editor then says how to get one, and stops polling.
let tokenRefused = false;

const refusalListeners = new Set<() => void>();

// Returns true when the backend refused the token of this tab, or the tab has
// none.
export function isTokenRefused(): boolean {
  return tokenRefused;
}

// Takes whether the token is refused; returns nothing. Records it and, when
// it changes, tells the listeners.
function setTokenRefused(refused: boolean): void {
  if (tokenRefused !== refused) {
    tokenRefused = refused;
    refusalListeners.forEach(listener => listener());
  }
}

// Takes nothing; returns nothing. Records the token of the tab as refused.
export function markTokenRefused(): void {
  setTokenRefused(true);
}

// Takes nothing; returns nothing. Removes the mark that the token of the tab
// is refused; the token itself stays as it is.
export function unmarkTokenRefused(): void {
  setTokenRefused(false);
}

// Takes a listener; returns the function that unsubscribes it. The listener
// is called whenever the token becomes refused or taken again.
export function subscribeTokenRefused(listener: () => void): () => void {
  refusalListeners.add(listener);
  return () => {
    refusalListeners.delete(listener);
  };
}

// Takes the input of a request; returns true when it is a path of the backend
// itself (a relative URL): the token goes to no other site.
function isBackendPath(input: string): boolean {
  return input.startsWith("/") && !input.startsWith("//");
}

/**
 * Takes the input and the options of a request, as fetch does; returns the
 * response of the fetch of the moment (which the MCP server and the tests
 * replace), with the token added for a path of the backend. A request refused
 * for its token (401) marks the token refused.
 */
export async function apiFetch(input: string, init?: RequestInit): Promise<Response> {
  const token = isBackendPath(input) ? tokenSource() : null;

  let response: Response;
  if (token === null) {
    response = await (init === undefined ? fetch(input) : fetch(input, init));
  } else {
    const headers = new Headers(init?.headers);
    headers.set("Authorization", `Bearer ${token}`);
    response = await fetch(input, { ...init, headers });
  }

  if (response.status === 401 && isBackendPath(input)) {
    markTokenRefused();
  }
  return response;
}
