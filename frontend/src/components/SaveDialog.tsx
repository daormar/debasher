import { useState } from "react";

import { useProgram } from "../store/ProgramContext";
import Dialog, { DialogButtons } from "./Dialog";
import DirectoryBrowser, { DIRECTORY_DIALOG_SIZE } from "./DirectoryBrowser";

interface Props {
  onClose: () => void;
}

export default function SaveDialog({ onClose }: Props) {

  const { program, save, isRunInProgress } = useProgram();

  const [homeDir, setHomeDir] =
    useState(program.homeDir);

  const [isSaving, setSaving] =
    useState(false);

  const [error, setError] =
    useState<string | null>(null);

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

      <DirectoryBrowser initialPath={homeDir} onPathChange={setHomeDir} allowMissing />

      {isRunInProgress && (
        <div style={{ color: "#8a6d00", fontSize: 14 }}>
          A run is in progress for this program's output directory.
          Saving is disabled until it finishes: it would overwrite
          the script that not-yet-started processes read from disk
          when they start.
        </div>
      )}

      {error && (
        <div style={{ color: "#b00020", fontSize: 14 }}>
          {error}
        </div>
      )}

      <DialogButtons>

        <button onClick={onClose} disabled={isSaving}>
          Cancel
        </button>

        <button
          onClick={handleSave}
          disabled={
            isSaving || isRunInProgress || !homeDir.trim()
          }
        >
          {isSaving ? "Saving..." : "Save"}
        </button>

      </DialogButtons>

    </Dialog>

  );

}
