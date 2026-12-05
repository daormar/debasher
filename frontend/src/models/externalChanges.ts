import type { Program } from "./program";

// Takes a program; returns its program model as text, every field but the
// digest and the home directory, which loading replaces, with the keys of
// every object in order, so that the order in which an edit built an object
// does not count, and with no field that holds undefined, which a saved
// program cannot hold.
export function getSavedContent(program: Program): string {
  const kept: Partial<Program> = { ...program };
  delete kept.digest;
  delete kept.homeDir;
  return JSON.stringify(sortKeysDroppingUndefined(kept));
}

// Takes a value of JSON; returns it with the keys of every object sorted
// and the keys that hold undefined left out, arrays kept in their order.
function sortKeysDroppingUndefined(value: unknown): unknown {
  if (Array.isArray(value)) {
    return value.map(sortKeysDroppingUndefined);
  }
  if (value !== null && typeof value === "object") {
    const record = value as Record<string, unknown>;
    return Object.fromEntries(
      Object.keys(record)
        .filter(key => record[key] !== undefined)
        .sort()
        .map(key => [key, sortKeysDroppingUndefined(record[key])])
    );
  }
  return value;
}

// Takes the program of the tab and the program as it was last loaded or
// saved; returns true when the first holds changes that the second does not
// (what leaving the editor would lose).
export function hasUnsavedChanges(program: Program, saved: Program): boolean {
  return getSavedContent(program) !== getSavedContent(saved);
}

// What the editor does when it learns the digest of the program saved in
// the home directory: nothing, clear the question asked about a digest that
// the tab has since caught up with, load the program again, or ask the user.
export type DiskDigestAction = "none" | "clear" | "reload" | "ask";

export interface DiskDigestState {
  // The digest the tab loaded or last saved.
  tabDigest: string;
  // The digest of the program saved on disk, null when there is none.
  diskDigest: string | null;
  unsavedChanges: boolean;
}

// Takes the digest of the tab, the one on disk and whether the tab holds
// unsaved changes; returns what the editor does: nothing when there is no
// program on disk, "clear" when the tab holds the digest on disk, else
// "reload" or "ask".
export function decideDiskDigestAction(state: DiskDigestState): DiskDigestAction {
  const { tabDigest, diskDigest, unsavedChanges } = state;
  if (diskDigest === null) {
    return "none";
  }
  // Once the tab holds the digest on disk, whoever brought it there,
  // nothing is left to ask
  if (diskDigest === tabDigest) {
    return "clear";
  }
  // Someone else saved the program: a tab with nothing unsaved loses
  // nothing by loading it again
  return unsavedChanges ? "ask" : "reload";
}
