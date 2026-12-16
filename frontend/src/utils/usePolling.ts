import { useEffect, useRef, useSyncExternalStore } from "react";

import { isTokenRefused, subscribeTokenRefused } from "../api/apiFetch";

interface PollingOptions {
  intervalMs: number;
  // Whether to poll at all.
  enabled: boolean;
  // Polling starts over, with a poll in flight cancelled, when it changes.
  resetKey?: string;
  // Whether the first poll comes at once each time that polling starts, and
  // not `intervalMs` later.
  immediate?: boolean;
}

// Takes `poll` and its options (see PollingOptions); returns nothing. Calls
// the latest `poll` every `intervalMs` while `enabled` holds, the page is
// visible and the backend has not refused the token of the tab, for which it
// would refuse every poll. A poll never starts while the one before is in
// flight, and `isCancelled` tells one in flight that polling stopped or
// started over, so that it changes nothing. A poll that fails is left to the
// next one.
export function usePolling(
  poll: (isCancelled: () => boolean) => Promise<void>,
  { intervalMs, enabled, resetKey = "", immediate = false }: PollingOptions
) {

  const pollRef =
    useRef(poll);

  const tokenRefused =
    useSyncExternalStore(subscribeTokenRefused, isTokenRefused);

  useEffect(() => {
    pollRef.current = poll;
  });

  useEffect(() => {

    if (!enabled || tokenRefused) {
      return;
    }

    let cancelled = false;
    let inFlight = false;

    async function tick() {
      if (inFlight || document.hidden) {
        return;
      }
      inFlight = true;
      try {
        await pollRef.current(() => cancelled);
      } catch {
        // The next poll tries again.
      } finally {
        inFlight = false;
      }
    }

    if (immediate) {
      tick();
    }
    const interval = window.setInterval(tick, intervalMs);

    return () => {
      cancelled = true;
      window.clearInterval(interval);
    };

  }, [enabled, tokenRefused, intervalMs, resetKey, immediate]);

}
