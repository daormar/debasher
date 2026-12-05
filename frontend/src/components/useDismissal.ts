import { useState } from "react";

// Takes what a message shows now, such as the run phase; returns whether the
// user dismissed it, and a function that dismisses it. A dismissal holds
// until what the message shows changes.
export function useDismissal(shown: string): [boolean, () => void] {

  const [dismissed, setDismissed] = useState<string | null>(null);

  // Something new to show: the last dismissal no longer applies. Set during
  // the render, as React allows for a state that follows a prop, so that the
  // dismissal is forgotten before anything is drawn
  if (dismissed !== null && dismissed !== shown) {
    setDismissed(null);
  }

  return [dismissed === shown, () => setDismissed(shown)];

}
