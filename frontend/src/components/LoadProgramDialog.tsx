import { useState } from "react";
import type { Program } from "../models/program";
import { loadProgram } from "../storage/programStorage";
import Dialog, { DialogButtons } from "./Dialog";
import DirectoryBrowser, { DIRECTORY_DIALOG_SIZE } from "./DirectoryBrowser";

interface Props {
  onLoad: (program: Program) => void;
  onClose: () => void;
}

export default function LoadProgramDialog({ onLoad, onClose }: Props) {

  const [currentDir, setCurrentDir] =
    useState("");

  const [isLoading, setLoading] =
    useState(false);

  const [error, setError] =
    useState<string | null>(null);

  async function handleLoad() {

    if (!currentDir.trim()) {
      setError("Please browse to a program directory.");
      return;
    }

    setLoading(true);
    setError(null);

    try {
      const program = await loadProgram(currentDir.trim());
      onLoad(program);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load program."
      );
    } finally {
      setLoading(false);
    }

  }

  return (

    <Dialog title="Load program" style={DIRECTORY_DIALOG_SIZE}>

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

        <button onClick={handleLoad} disabled={isLoading || !currentDir.trim()}>
          {isLoading ? "Loading..." : "Load"}
        </button>

      </DialogButtons>

    </Dialog>

  );

}
