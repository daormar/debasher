import { useState } from "react";

import { useProgram } from "../store/ProgramContext";
import type { ProgramProcess } from "../models/process";
import CodeDialog from "./CodeDialog";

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
    <CodeDialog
      title={`Manual Configuration: ${process.name}`}
      language="bash"
      draft={draft}
      onDraftChange={setDraft}
      onSave={handleSave}
      onClose={onClose}
    />
  );

}
