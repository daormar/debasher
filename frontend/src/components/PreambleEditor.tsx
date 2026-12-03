import { useState } from "react";
import CodeMirror from "@uiw/react-codemirror";

import { useProgram } from "../store/ProgramContext";
import { languageExtensions } from "./codeLanguages";
import Dialog, { DialogButtons } from "./Dialog";

interface Props {
  onClose: () => void;
}

export default function PreambleEditor({ onClose }: Props) {

  const {
    program,
    setPreamble,
  } = useProgram();

  const [draft, setDraft] =
    useState(program.preamble);

  function handleSave() {
    setPreamble(draft);
    onClose();
  }

  return (

    <Dialog title="Preamble" style={{ width: "60%", maxWidth: 720 }}>

      <div
        style={{
          border: "1px solid #ccc",
        }}
      >

        <CodeMirror

          value={draft}

          height="320px"

          placeholder="# Bash code to run before the program..."

          extensions={languageExtensions("bash")}

          // The setter itself, which keeps its identity: a new function at each

          // render would reconfigure the editor (see languageExtensions).

          onChange={setDraft}

        />

      </div>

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
