import { useState } from "react";
import type { Program } from "../models/program";
import { loadProgram } from "../storage/programStorage";
import Dialog, { DialogButtons } from "./Dialog";
import DirectoryBrowser, { DIRECTORY_DIALOG_SIZE } from "./DirectoryBrowser";

interface Props {
  onAdd: (loaded: Program, loadedDir: string) => void;
  onClose: () => void;
}

export default function AddProgramDialog({ onAdd, onClose }: Props) {

  const [currentDir, setCurrentDir] =
    useState("");

  const [isLoading, setLoading] =
    useState(false);

  const [error, setError] =
    useState<string | null>(null);

  async function handleAdd() {

    if (!currentDir.trim()) {
      setError("Please browse to a program directory.");
      return;
    }

    setLoading(true);
    setError(null);

    try {
      const dir = currentDir.trim();
      const loaded = await loadProgram(dir);
      onAdd(loaded, dir);
      onClose();
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load program."
      );
    } finally {
      setLoading(false);
    }

  }

  return (

    <Dialog title="Add program" style={DIRECTORY_DIALOG_SIZE}>

      <p style={{ margin: 0, fontSize: 13, color: "#555" }}>
        Adds every process from a previously-saved program into this one,
        as a group generated via debasher::add_debasher_program.
      </p>

      <DirectoryBrowser initialPath="" onPathChange={setCurrentDir} />

      {error && (
        <div style={{ color: "#b00020", fontSize: 14 }}>
          {error}
        </div>
      )}

      <DialogButtons>

        <button onClick={onClose} disabled={isLoading}>
          Cancel
        </button>

        <button onClick={handleAdd} disabled={isLoading || !currentDir.trim()}>
          {isLoading ? "Adding..." : "Add"}
        </button>

      </DialogButtons>

    </Dialog>

  );

}
