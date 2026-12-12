import { Fragment, type ReactNode } from "react";

import { useProgram } from "../store/ProgramContext";
import type { FuncLanguage, ProgramProcess } from "../models/process";
import { OPTIONS_HANDLER_HEADER, buildOptionsHandlerPrompt } from "../models/optionsHandlerPrompt";
import CodeDialog from "./CodeDialog";
import FuncLanguageSelect, { useLanguageDrafts } from "./FuncLanguageSelect";

interface Props {
  process: ProgramProcess;
  onClose: () => void;
  // The mode whose code the dialog edits: arrayCode or generatorSizeCode
  mode: "array" | "generator";
  title: string;
  // What a new draft of each language starts from
  templates: Record<FuncLanguage, string>;
  // What the code has to do, in each language; the Bash one is followed by
  // the header that precedes the code
  pythonHelp: ReactNode;
  bashHelp: ReactNode;
}

// Takes a process, its options handler mode, the title, the first code and
// the help of each language, and what to do on close; shows the
// configuration dialog of a mode of several tasks: its code, in Bash or in
// Python, with the prompt panel. ArrayConfigEditor and GeneratorConfigEditor
// are this dialog for each mode.
export default function TasksCodeEditor({ process, onClose, mode, title, templates, pythonHelp, bashHelp }: Props) {

  const { program, setOptionsHandler } = useProgram();

  const codeField = mode === "array" ? "arrayCode" : "generatorSizeCode";

  const { language, setLanguage, draft, setDraft } = useLanguageDrafts(
    process.optionsHandler.language ?? "bash",
    process.optionsHandler[codeField],
    templates,
  );

  function handleSave() {

    setOptionsHandler(process.id, {
      ...process.optionsHandler,
      mode,
      [codeField]: draft,
      language,
    });

    onClose();

  }

  const help = language === "python" ? pythonHelp : (
    <>
      {bashHelp} Taking into account that it will be preceded by the
      following variable initialization:
      {OPTIONS_HANDLER_HEADER.map(line => (
        <Fragment key={line}>
          <br />
          <code>{line}</code>
        </Fragment>
      ))}
    </>
  );

  return (
    <CodeDialog
      title={`${title}: ${process.name}`}
      titleControls={<FuncLanguageSelect value={language} onChange={setLanguage} />}
      help={help}
      language={language}
      draft={draft}
      onDraftChange={setDraft}
      buildPrompt={codeRequest => buildOptionsHandlerPrompt(program, process, mode, draft, codeRequest, language)}
      onSave={handleSave}
      onClose={onClose}
    />
  );

}
