import { useState } from "react";
import CodeMirror from "@uiw/react-codemirror";

import { useProgram } from "../store/ProgramContext";
import { languageExtensions } from "./codeLanguages";
import type { ProgramProcess } from "../models/process";
import Dialog, { DialogButtons } from "./Dialog";

interface Props {
  process: ProgramProcess;
  onClose: () => void;
}

export default function ManualConfigEditor({ process, onClose }: Props) {

  const { setOptionsHandler } = useProgram();

  const [draft, setDraft] =
    useState(process.optionsHandler.manualCode ?? "");

  function handleSave() {

    setOptionsHandler(process.id, {
      ...process.optionsHandler,
      mode: "manual",
      manualCode: draft,
    });

    onClose();

  }

  return (

    <Dialog title={`Manual Configuration: ${process.name}`} style={{ width: "70%", maxWidth: 900 }}>

      <div
        style={{
          border: "1px solid #ccc",
        }}
      >

        <CodeMirror

          value={draft}

          height="400px"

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
