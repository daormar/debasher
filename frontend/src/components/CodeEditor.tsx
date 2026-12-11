import { useState } from "react";

import { useProgram } from "../store/ProgramContext";
import { generateCodeTemplate, isCodeStillTemplate } from "../models/codeTemplates";
import { buildCodePrompt } from "../models/codePrompt";
import type { ProgramProcess } from "../models/process";
import CodeDialog from "./CodeDialog";

interface Props {
  process: ProgramProcess;
  onClose: () => void;
}

// Takes a process of a general program and what to do on close; shows the
// code editor of the process, whose draft starts as its template while its
// code is still one.
export default function CodeEditor({ process, onClose }: Props) {

  const { program, setProcessCode } = useProgram();

  const [draft, setDraft] = useState(() =>
    isCodeStillTemplate(process.code)
      ? generateCodeTemplate(program, process)
      : process.code
  );

  function handleSave() {
    setProcessCode(process.id, draft);
    onClose();
  }

  return (
    <CodeDialog
      title={`Code: ${process.name} (${process.language})`}
      language={process.language}
      draft={draft}
      onDraftChange={setDraft}
      buildPrompt={codeRequest => buildCodePrompt(program, process, draft, codeRequest)}
      onSave={handleSave}
      onClose={onClose}
    />
  );

}
