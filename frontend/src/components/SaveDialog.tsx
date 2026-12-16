import { useState } from "react";

import { useProgram } from "../store/ProgramContext";
import { isSessionActive, useClaudeTerminal } from "../store/ClaudeTerminalContext";
import Dialog, { DialogButtons, DialogError } from "./Dialog";
import DirectoryBrowser, { DIRECTORY_DIALOG_SIZE } from "./DirectoryBrowser";

interface Props {
  onClose: () => void;
}

// Takes what to do when the dialog closes; shows "Save" of the toolbar, which
// saves the program into a directory that the user picks. Saves nothing during a
// run in progress, nor into another directory while the program has a session of
// Claude Code in the page.
export default function SaveDialog({ onClose }: Props) {

  const { program, save, isRunInProgress } = useProgram();

  const { phase } = useClaudeTerminal();

  const [homeDir, setHomeDir] =
    useState(program.homeDir);

  // The home directory of the program as the browser of directories names it,
  // with no symbolic links: the first path that it reports
  const [ownDir, setOwnDir] =
    useState<string | null>(null);

  const [isSaving, setSaving] =
    useState(false);

  const [error, setError] =
    useState<string | null>(null);

  function handlePathChange(path: string) {
    setHomeDir(path);
    setOwnDir(current => current ?? path);
  }

  // A session works on the directory where it started, so it would go on
  // changing the copy that the program leaves behind
  const target = trimSlashes(homeDir);
  const leavesSession = isSessionActive(phase)
    && homeDir.trim() !== ""
    && target !== trimSlashes(program.homeDir)
    && target !== trimSlashes(ownDir ?? "");

  async function handleSave() {

    if (!homeDir.trim()) {
      setError("Please enter a directory to save the program into.");
      return;
    }

    setSaving(true);
    setError(null);

    try {
      await save(homeDir.trim());
      onClose();
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to save program."
      );
    } finally {
      setSaving(false);
    }

  }

  return (

    <Dialog title="Save program" style={DIRECTORY_DIALOG_SIZE}>

      <DirectoryBrowser initialPath={homeDir} onPathChange={handlePathChange} allowMissing />

      {isRunInProgress && (
        <div style={{ color: "#8a6d00", fontSize: 14 }}>
          A run is in progress for this program's output directory.
          Saving is disabled until it finishes: it would overwrite
          the script that not-yet-started processes read from disk
          when they start.
        </div>
      )}

      {leavesSession && (
        <div style={{ color: "#8a6d00", fontSize: 14 }}>
          Claude Code is open in the page on this program,
          in {program.homeDir}, and would go on working there. End
          the session to save the program into another directory.
        </div>
      )}

      <DialogError message={error} />

      <DialogButtons>

        <button onClick={onClose} disabled={isSaving}>
          Cancel
        </button>

        <button
          onClick={handleSave}
          disabled={
            isSaving || isRunInProgress || leavesSession || !homeDir.trim()
          }
        >
          {isSaving ? "Saving..." : "Save"}
        </button>

      </DialogButtons>

    </Dialog>

  );

}

// Takes a path; returns the path without blanks around it nor slashes at its
// end.
function trimSlashes(path: string): string {
  return path.trim().replace(/\/+$/, "");
}
