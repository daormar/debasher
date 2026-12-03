import { useState } from "react";

import { useProgram } from "../store/ProgramContext";
import { useInheritedSharedDirs } from "./useInheritedSharedDirs";
import Dialog, { DialogButtons } from "./Dialog";

interface Props {
  onClose: () => void;
}

// One shared directory name per line: blank lines are dropped on save,
// so stray empty lines left while editing don't turn into bogus entries.
function linesToSharedDirs(text: string): string[] {
  return text
    .split("\n")
    .map(line => line.trim())
    .filter(line => line !== "");
}

export default function SharedDirsEditor({ onClose }: Props) {

  const {
    program,
    setSharedDirs,
  } = useProgram();

  const [draft, setDraft] =
    useState(program.sharedDirs.join("\n"));

  // Shared directories reachable from this program but not declared by
  // it: inherited from a module it loads. Shown separately, read-only: they
  // aren't this program's own to edit, since sharedDirs is what script
  // generation emits from.
  const { inherited, error } = useInheritedSharedDirs(program, true);

  function handleSave() {
    setSharedDirs(linesToSharedDirs(draft));
    onClose();
  }

  return (

    <Dialog title="Shared directories" style={{ width: "60%", maxWidth: 720 }}>

      <textarea

        value={draft}

        onChange={(event) =>
          setDraft(event.target.value)
        }

        rows={12}

        spellCheck={false}

        placeholder="One directory name per line..."

        style={{
          width: "100%",
          fontFamily: "ui-monospace, Consolas, monospace",
          resize: "vertical",
        }}

      />

      {(inherited.length > 0 || error) && (

        <>

          <h4 style={{ margin: 0 }}>
            Previously defined (inherited) shared directories
          </h4>

          <textarea

            value={error || inherited.join("\n")}

            readOnly

            rows={6}

            spellCheck={false}

            style={{
              width: "100%",
              fontFamily: "ui-monospace, Consolas, monospace",
              resize: "vertical",
              background: "#f0f0f0",
              color: "#555",
            }}

          />

        </>

      )}

      <DialogButtons>

        <button onClick={onClose}>
          Cancel
        </button>

        <button onClick={handleSave}>
          Save
        </button>

      </DialogButtons>

    </Dialog>

  );

}
