import { useEffect, useState } from "react";

import { getFileContent, writeFileContent } from "../api/programFilesApi";
import type { ProgramProcess } from "../models/process";
import type { Program } from "../models/program";
import {
  TEST_DIR,
  getDefaultTestFileName,
  findTestFileNameProblem,
  getTestFilePath,
  buildTestSkeleton,
  describeTestSkeleton,
} from "../models/testSkeleton";
import Dialog, { DialogButtons, DialogError } from "./Dialog";

interface Props {
  program: Program;
  process: ProgramProcess;
  // Opens a test file in the program files panel, with a line to show
  // above it, if any.
  onOpen: (path: string, notice?: string) => void;
  onClose: () => void;
}

// Takes a program, one of its processes, what opens a test file and what to
// do on close; shows "Add test", which says which file it writes and what the
// skeleton is, lets the user change its name, and writes it only when asked.
// A file that exists when the dialog checks is opened, not overwritten.
export default function AddTestDialog({ program, process, onOpen, onClose }: Props) {

  const [fileName, setFileName] =
    useState(() => getDefaultTestFileName(program, process));

  // The name of a file of the test directory that exists, which the dialog
  // offers to open instead of writing it
  const [existing, setExisting] =
    useState<string | null>(null);

  const [error, setError] =
    useState<string | null>(null);

  const [isPending, setPending] =
    useState(false);

  const problem = findTestFileNameProblem(program, fileName);

  // The proposed name may be that of a test written before. A failed read is
  // ignored: Create checks again before it writes
  useEffect(() => {
    const proposed = getDefaultTestFileName(program, process);
    getFileContent(program.homeDir, getTestFilePath(proposed))
      .then(file => {
        if (file.kind !== "missing") {
          setExisting(proposed);
        }
      })
      .catch(() => undefined);
  }, [program, process]);

  // Takes nothing; writes the skeleton under the name of the dialog and opens
  // it, or turns the dialog to Open when the file exists
  async function handleCreate() {
    // A name that the test runner would not run is never written
    if (problem) {
      return;
    }
    setPending(true);
    setError(null);
    const path = getTestFilePath(fileName);
    try {
      // Checked again on the server: the name may have changed since the
      // dialog opened, or the file been written since
      if ((await getFileContent(program.homeDir, path)).kind !== "missing") {
        // Only turns the dialog to Open: the file is the user's
        setExisting(fileName);
        return;
      }
      // create makes the test directory if it does not exist yet
      await writeFileContent(program.homeDir, program.name, path, buildTestSkeleton(program, process), true);
      // The line says what to do with the skeleton while the file is open
      onOpen(path, `Created ${path}: fill in its TODOs, then remove the line that makes each test fail.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to add the test.");
    } finally {
      setPending(false);
    }
  }

  const exists = existing !== null && existing === fileName;

  return (

    <Dialog title={`Add test for ${process.name}`} style={{ width: "60%", maxWidth: 560, fontSize: 14 }}>

      <label style={{ display: "flex", alignItems: "center", gap: 4 }}>
        File:
        <span style={{ fontFamily: "monospace" }}>{TEST_DIR}/</span>
        <input
          type="text"
          value={fileName}
          onChange={event => {
            setFileName(event.target.value.trim());
            setError(null);
          }}
          style={{ flex: 1, fontFamily: "monospace", fontSize: 13 }}
        />
      </label>

      <DialogError message={problem} />

      {exists ? (
        <div>
          {getTestFilePath(fileName)} already exists: open it, or choose another name for a new test.
        </div>
      ) : (
        <div>
          {describeTestSkeleton(program, process)}
        </div>
      )}

      <DialogError message={error} />

      <DialogButtons>

        <button onClick={onClose} disabled={isPending}>
          Cancel
        </button>

        {exists ? (
          <button onClick={() => onOpen(getTestFilePath(fileName))}>
            Open
          </button>
        ) : (
          <button onClick={handleCreate} disabled={isPending || problem !== null}>
            {isPending ? "Creating..." : "Create"}
          </button>
        )}

      </DialogButtons>

    </Dialog>

  );

}
