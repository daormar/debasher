import { useState, type ReactNode } from "react";
import type { Program } from "../models/program";
import { loadProgram } from "../storage/programStorage";
import Dialog, { DialogButtons, DialogError } from "./Dialog";
import DirectoryBrowser, { DIRECTORY_DIALOG_SIZE } from "./DirectoryBrowser";

interface Props {
  title?: string;
  // The label of the button that loads the program.
  actionLabel?: string;
  // What is said above the directories, if anything.
  children?: ReactNode;
  // Takes the program loaded and its home directory; an error that it throws
  // is shown in the dialog, which stays open.
  onLoad: (program: Program, homeDir: string) => void;
  onClose: () => void;
}

// Loads the program of the directory that the user chooses: to open it in the
// editor, or to add it to the one open (see AddProgramDialog).
export default function LoadProgramDialog({
  title = "Load program",
  actionLabel = "Load",
  children,
  onLoad,
  onClose,
}: Props) {

  const [currentDir, setCurrentDir] =
    useState("");

  const [isLoading, setLoading] =
    useState(false);

  const [error, setError] =
    useState<string | null>(null);

  async function handleLoad() {

    const homeDir = currentDir.trim();

    if (!homeDir) {
      setError("Please browse to a program directory.");
      return;
    }

    setLoading(true);
    setError(null);

    try {
      onLoad(await loadProgram(homeDir), homeDir);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load program."
      );
    } finally {
      setLoading(false);
    }

  }

  return (

    <Dialog title={title} style={DIRECTORY_DIALOG_SIZE}>

      {children}

      <DirectoryBrowser initialPath="" onPathChange={setCurrentDir} />

      <DialogError message={error} />

      <DialogButtons>

        <button onClick={onClose} disabled={isLoading}>
          Cancel
        </button>

        <button onClick={handleLoad} disabled={isLoading || !currentDir.trim()}>
          {isLoading ? "Loading..." : actionLabel}
        </button>

      </DialogButtons>

    </Dialog>

  );

}
