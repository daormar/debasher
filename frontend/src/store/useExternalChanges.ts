import { useState } from "react";
import type { RefObject } from "react";

import type { Program } from "../models/program";
import { hasUnsavedChanges, decideDiskDigestAction } from "../models/externalChanges";
import { getProgramDigest } from "../storage/programStorage";
import { usePolling } from "../utils/usePolling";

export const DISK_DIGEST_POLL_INTERVAL_MS = 3000;

// The requests of the tab that write the program: how many are in
// flight, and how many have been answered. A digest read while one was in
// flight, or before one was answered, may be the tab's own, not yet taken.
export interface ProgramWrites {
  inFlight: number;
  answered: number;
}

interface Options {
  homeDir: string;
  // The latest program, and the program as it was last loaded or saved,
  // both ahead of the render: whether the program holds unsaved changes is
  // decided from them when a digest is read, never from a render before.
  programRef: RefObject<Program>;
  savedProgramRef: RefObject<Program>;
  writesRef: RefObject<ProgramWrites>;
  // Replaces the program of the tab with the one saved in its home
  // directory.
  reloadFromDisk: () => Promise<void>;
}

/**
 * Takes the home directory, the refs of the program, of the program last
 * saved and of the writes in flight, and the function that loads the
 * program again; polls the digest of the artifact there every
 * DISK_DIGEST_POLL_INTERVAL_MS while the page is visible, and loads the
 * program again into a tab with nothing unsaved. Returns
 * `externalDigest`, the digest on disk that the user is asked about, null
 * when there is none, and `askAbout`, which sets it when a write of the
 * tab is refused for it.
 */
export function useExternalChanges({ homeDir, programRef, savedProgramRef, writesRef, reloadFromDisk }: Options) {

  const [externalDigest, setExternalDigest] =
    useState<string | null>(null);

  usePolling(async isCancelled => {
    const writes = writesRef.current;
    // A digest read during a write of the tab may be that write's own
    if (writes.inFlight > 0) {
      return;
    }
    const answered = writes.answered;
    const diskDigest = await getProgramDigest(homeDir);
    // A write of the tab may have started, or started and been answered,
    // while the digest was read
    if (isCancelled() || writes.inFlight > 0 || writes.answered !== answered) {
      return;
    }
    // Unsaved changes are decided now, from the latest program, so that an
    // edit made during the reading is not lost
    const action = decideDiskDigestAction({
      tabDigest: programRef.current.digest ?? "",
      diskDigest,
      unsavedChanges: hasUnsavedChanges(programRef.current, savedProgramRef.current),
    });
    if (action === "clear") {
      setExternalDigest(null);
    } else if (action === "ask") {
      setExternalDigest(diskDigest);
    } else if (action === "reload") {
      await reloadFromDisk();
      setExternalDigest(null);
    }
  }, { intervalMs: DISK_DIGEST_POLL_INTERVAL_MS, enabled: Boolean(homeDir), resetKey: homeDir });

  return { externalDigest, askAbout: setExternalDigest };

}
