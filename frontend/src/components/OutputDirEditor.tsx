import { useState } from "react";

import { useProgram } from "../store/ProgramContext";
import Dialog, { DialogButtons } from "./Dialog";
import DirectoryBrowser, { DIRECTORY_DIALOG_SIZE } from "./DirectoryBrowser";

interface Props {
  onClose: () => void;
}

export default function OutputDirEditor({ onClose }: Props) {

  const {
    program,
    isRunInProgress,
    setOutputDir,
  } = useProgram();

  const [draft, setDraft] =
    useState(program.outputDir);

  const [error, setError] =
    useState<string | null>(null);

  // Only by the text, as a notice before the dialog closes, which saves
  // nothing: the backend compares the directories at the next save
  const conflictsWithHomeDir =
    !!program.homeDir.trim() && draft.trim() === program.homeDir.trim();

  function handleSave() {
    if (conflictsWithHomeDir) {
      return;
    }
    try {
      setOutputDir(draft);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to set output directory.");
    }
  }

  return (

    <Dialog title="Output directory" style={DIRECTORY_DIALOG_SIZE}>

      <DirectoryBrowser initialPath={draft} onPathChange={setDraft} allowMissing />

      {conflictsWithHomeDir && (
        <div style={{ color: "#8a6d00", fontSize: 14 }}>
          This matches the program's save directory ({program.homeDir}).
          Running here would mix engine-internal files into the saved
          program, and "Reset output directory" would delete it. Pick a
          different directory.
        </div>
      )}

      {isRunInProgress && (
        <div style={{ color: "#8a6d00", fontSize: 14 }}>
          A run is in progress for this program's output directory.
          Changing it is disabled until the run finishes.
        </div>
      )}

      {error && (
        <div style={{ color: "#b00020", fontSize: 14 }}>
          {error}
        </div>
      )}

      <DialogButtons>

        <button onClick={onClose}>
          Cancel
        </button>

        <button
          onClick={handleSave}
          disabled={conflictsWithHomeDir || isRunInProgress || !draft.trim()}
        >
          Save
        </button>

      </DialogButtons>

    </Dialog>

  );

}
