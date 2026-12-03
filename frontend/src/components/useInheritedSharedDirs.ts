import { useEffect, useState } from "react";

import type { Program } from "../models/program";
import { getReachableSharedDirs } from "../storage/programStorage";

/**
 * Takes a program and whether its shared directories are needed; asks the
 * backend for them once they are, and returns the names that the program
 * does not declare itself (`inherited`, from the modules that its preamble
 * loads, none until the answer) and why they could not be had (`error`, ""
 * when they could).
 */
export function useInheritedSharedDirs(program: Program, needed: boolean) {

  const [reachable, setReachable] = useState<string[]>([]);

  const [error, setError] = useState("");

  useEffect(() => {
    if (!needed) {
      return;
    }
    let cancelled = false;
    getReachableSharedDirs(program)
      .then(sharedDirs => {
        if (!cancelled) {
          setReachable(sharedDirs);
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : String(err));
        }
      });
    return () => {
      cancelled = true;
    };
    // Only when the dialog opens or first needs them: neither the preamble nor
    // the shared directories of the program change while it is open
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [needed]);

  return { inherited: reachable.filter(name => !program.sharedDirs.includes(name)), error };

}
