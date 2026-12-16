import { useState } from "react";
import { modDirFromLines } from "../models/modDir";
import type { Program } from "../models/program";
import { importProgram } from "../storage/programStorage";
import Dialog, { DialogButtons, DialogError } from "./Dialog";
import FileBrowserModal from "./FileBrowserModal";
import ModDirField from "./ModDirField";

interface Props {
  onImport: (program: Program) => void;
  onClose: () => void;
}

// Takes the path of a file; returns its directory, or "" when there is none,
// for which the dialog browses the home directory of the server.
function parentDirOf(path: string): string {
  const slash = path.lastIndexOf("/");
  return slash <= 0 ? "" : path.slice(0, slash);
}

export default function ImportProgramDialog({ onImport, onClose }: Props) {

  const [scriptPath, setScriptPath] =
    useState("");

  const [debasherModDir, setDebasherModDir] =
    useState("");

  const [isImporting, setImporting] =
    useState(false);

  const [error, setError] =
    useState<string | null>(null);

  const [fileBrowserOpen, setFileBrowserOpen] =
    useState(false);

  async function handleImport() {

    if (!scriptPath.trim()) {
      setError("Please enter a script path.");
      return;
    }

    setImporting(true);
    setError(null);

    try {
      const program = await importProgram(scriptPath.trim(), modDirFromLines(debasherModDir));
      onImport(program);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to import program."
      );
    } finally {
      setImporting(false);
    }

  }

  return (

    <Dialog title="Import program" style={{ width: "60%", maxWidth: 480 }}>

      <ModDirField

        value={debasherModDir}

        onChange={setDebasherModDir}

        optional

      />

      <label style={{ fontSize: 14 }}>
        Script path (.sh)
      </label>

      <div style={{ display: "flex", gap: 8 }}>

        <input

          type="text"

          value={scriptPath}

          onChange={(event) =>
            setScriptPath(event.target.value)
          }

          onKeyDown={(event) => {
            if (event.key === "Enter") {
              handleImport();
            }
          }}

          placeholder="/path/to/program.sh"

          style={{
            flex: 1,
          }}

        />

        <button
          type="button"
          onClick={() => setFileBrowserOpen(true)}
          disabled={isImporting}
        >
          Browse...
        </button>

      </div>

      {fileBrowserOpen && (
        <FileBrowserModal
          initialPath={parentDirOf(scriptPath)}
          fileExtensions={[".sh"]}
          onSelect={(path) => {
            setScriptPath(path);
            setFileBrowserOpen(false);
          }}
          onClose={() => setFileBrowserOpen(false)}
        />
      )}

      <DialogError message={error} />

      <DialogButtons>

        <button onClick={onClose} disabled={isImporting}>
          Cancel
        </button>

        <button onClick={handleImport} disabled={isImporting}>
          {isImporting ? "Importing..." : "Import"}
        </button>

      </DialogButtons>

    </Dialog>

  );

}
