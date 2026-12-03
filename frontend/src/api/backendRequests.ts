import { apiFetch } from "./apiFetch";

// What the clients of the backend share: sending a request and reading an
// answer that is an error.

// Takes a path of the backend, the body to send as JSON and, to be able to
// abort the request, a signal; returns the answer, whatever its status.
export async function postJson(path: string, body: unknown, signal?: AbortSignal): Promise<Response> {
  return apiFetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
}

// Takes an answer that is an error; returns the reason that the backend gives
// in it (`{"detail": "..."}`) or, without one, `fallback`, by default the body
// as it came.
export async function readErrorDetail(response: Response, fallback?: string): Promise<string> {
  const body = await response.text();

  try {
    const parsed = JSON.parse(body);
    if (typeof parsed?.detail === "string") {
      return parsed.detail;
    }
  } catch {
    // Not JSON: no reason to give.
  }

  return fallback ?? body;
}

// Takes an answer and a message; returns nothing, and throws an Error when the
// answer is an error, with its reason or, without one, with `message`.
export async function throwIfFailed(response: Response, message: string): Promise<void> {
  if (!response.ok) {
    throw new Error(await readErrorDetail(response, message));
  }
}

// Takes an answer and the code of a conflict; returns the detail of the answer
// when it is that conflict (a 409 with that code), null otherwise. The body of
// the answer can still be read afterwards.
export async function readConflictDetail(
  response: Response,
  code: string
): Promise<Record<string, unknown> | null> {
  if (response.status !== 409) {
    return null;
  }
  // A body is read only once: this reads a copy.
  const body = await response.clone().json().catch(() => null);
  return body?.detail?.code === code ? body.detail : null;
}
