import { useState, type ReactNode } from "react";
import CodeMirror from "@uiw/react-codemirror";

import type { ProcessLanguage } from "../models/process";
import { languageExtensions } from "./codeLanguages";
import CodePromptPanel, { CodePromptButton } from "./CodePromptPanel";
import Dialog, { DialogButtons } from "./Dialog";

interface Props {
  title: string;
  // What goes before the button of the prompt panel, such as the language.
  titleControls?: ReactNode;
  // What the code has to do, shown above it.
  help?: ReactNode;
  language: ProcessLanguage;
  draft: string;
  // Keeps its identity across renders, as a state setter does: a new function
  // at each render would reconfigure the editor (see languageExtensions).
  onDraftChange: (draft: string) => void;
  // Takes the code request; returns the code prompt. Without it, the dialog
  // has no prompt panel.
  buildPrompt?: (codeRequest: string) => string;
  onSave: () => void;
  onClose: () => void;
}

// Takes the title, the code and its draft, what builds the code prompt (if
// any) and what to do on save and on close; shows the dialog that edits one
// piece of code, with the prompt panel beside it when it is opened. The code
// comes back by being pasted into the editor, like any code.
export default function CodeDialog({
  title,
  titleControls,
  help,
  language,
  draft,
  onDraftChange,
  buildPrompt,
  onSave,
  onClose,
}: Props) {

  const [isPromptOpen, setPromptOpen] = useState(false);

  const [codeRequest, setCodeRequest] = useState("");

  return (

    <Dialog
      title={title}
      titleControls={
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          {titleControls}
          {buildPrompt && (
            <CodePromptButton isOpen={isPromptOpen} onToggle={() => setPromptOpen(open => !open)} />
          )}
        </div>
      }
      style={{ width: isPromptOpen ? "92%" : "70%", maxWidth: isPromptOpen ? 1500 : 900 }}
    >

      {help && (
        <p style={{ margin: 0, color: "#666", fontSize: 13 }}>
          {help}
        </p>
      )}

      <div style={{ display: "flex", gap: 12, alignItems: "stretch" }}>

        <div style={{ flex: 1, minWidth: 0, border: "1px solid #ccc" }}>
          <CodeMirror
            value={draft}
            height="400px"
            extensions={languageExtensions(language)}
            onChange={onDraftChange}
          />
        </div>

        {buildPrompt && isPromptOpen && (
          <CodePromptPanel
            prompt={buildPrompt(codeRequest)}
            request={codeRequest}
            onRequestChange={setCodeRequest}
            pasteHint="Paste the code of the answer into the editor."
          />
        )}

      </div>

      <DialogButtons>

        <button onClick={onClose}>
          Cancel
        </button>

        <button onClick={onSave}>
          Save
        </button>

      </DialogButtons>

    </Dialog>

  );

}
