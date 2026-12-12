import { useState } from "react";

import { useProgram } from "../store/ProgramContext";
import { generateCodeTemplate, isCodeEmpty } from "../models/codeTemplates";
import { buildCodePrompt } from "../models/codePrompt";
import type { ProgramProcess } from "../models/process";
import CodeDialog from "./CodeDialog";

interface Props {
  process: ProgramProcess;
  onClose: () => void;
}

// Takes a process of a general program and what to do on close; shows the
// code editor of the process, whose draft starts as its template when the
// process has no code yet.
export default function CodeEditor({ process, onClose }: Props) {

  const { program, setProcessCode } = useProgram();

  // Once saved, even untouched, the code is the user's and shows as it is:
  // emptying it brings a fresh template back
  const [draft, setDraft] = useState(() =>
    isCodeEmpty(process.code)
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
