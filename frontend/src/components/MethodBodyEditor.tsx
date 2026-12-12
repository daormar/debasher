import { Fragment, useState } from "react";

import { useProgram } from "../store/ProgramContext";
import type { MethodCodeKey, ProgramProcess } from "../models/process";
import { ENV_DATA_SUMMARIES, PYTHON_SKIP_SUMMARY, getProcessMethod } from "../models/processMethods";
import { buildMethodPrompt } from "../models/methodPrompt";
import { SKIP_PY_TEMPLATE } from "../models/codeTemplates";
import CodeDialog from "./CodeDialog";
import Dialog, { DialogButtons } from "./Dialog";
import FuncLanguageSelect, { useLanguageDrafts } from "./FuncLanguageSelect";
import EnvDataEditor, { type EnvData, hasIncompleteRow, trimmedRows } from "./EnvDataEditor";

interface Props {
  process: ProgramProcess;
  methodKey: MethodCodeKey;
  onClose: () => void;
}

// Takes a process, the key of one of its additional methods and what to do
// on close; shows the editor of the method: its body, a skip file in Python
// for skip, or the data of the Conda environments or Docker images.
export default function MethodBodyEditor({
  process,
  methodKey,
  onClose,
}: Props) {

  const { program, setAdditionalMethods } = useProgram();

  const method = getProcessMethod(methodKey);

  const methods = process.additionalMethods;

  const isSkip = methodKey === "skipCode";

  // The skip method may be a skip file in Python; any other method is Bash
  const { language, setLanguage, draft, setDraft } = useLanguageDrafts(
    isSkip ? methods.skipLanguage ?? "bash" : "bash",
    methods[methodKey],
    { bash: "", python: SKIP_PY_TEMPLATE },
  );

  const initialData = readEnvData(process, methodKey);

  const [envData, setEnvData] = useState(initialData);

  const [isData, setIsData] = useState(
    initialData !== null && (initialData.rows.length > 0 || !methods[methodKey])
  );

  const showsData = envData !== null && isData;

  function handleSave() {

    const changes: Partial<typeof methods> = { [methodKey]: draft };
    if (isSkip) {
      changes.skipLanguage = language;
    }
    if (envData !== null) {
      const data = trimmedRows(envData);
      changes[methodKey] = showsData ? undefined : draft;
      if (data.kind === "conda") {
        changes.condaEnvs = showsData ? data.rows : [];
      } else {
        changes.dockerImgs = showsData ? data.rows : [];
      }
    }

    setAdditionalMethods(process.id, { ...methods, ...changes });

    onClose();

  }

  const title = `${method.name}: ${process.name}`;

  const titleControls = (
    <>
      {isSkip && <FuncLanguageSelect value={language} onChange={setLanguage} />}
      {envData !== null && (
        <label style={{ fontSize: 13, display: "flex", alignItems: "center", gap: 4 }}>
          Given as
          <select
            value={isData ? "data" : "body"}
            onChange={event => setIsData(event.target.value === "data")}
          >
            <option value="data">Data</option>
            <option value="body">Bash body</option>
          </select>
        </label>
      )}
    </>
  );

  if (showsData) {

    const isIncomplete = hasIncompleteRow(envData);

    return (

      <Dialog title={title} titleControls={titleControls} style={{ width: "70%", maxWidth: 900 }}>

        <p style={{ margin: 0, color: "#666", fontSize: 13 }}>
          {renderCodeSpans(ENV_DATA_SUMMARIES[envData.kind])}
        </p>

        <div style={{ border: "1px solid #ccc" }}>
          <EnvDataEditor data={envData} onChange={setEnvData} />
        </div>

        <DialogButtons>

          <button onClick={onClose}>
            Cancel
          </button>

          <button
            onClick={handleSave}
            disabled={isIncomplete}
            title={isIncomplete ? "Fill in or remove the incomplete rows" : undefined}
          >
            Save
          </button>

        </DialogButtons>

      </Dialog>

    );

  }

  return (
    <CodeDialog
      title={title}
      titleControls={titleControls}
      help={renderCodeSpans(isSkip && language === "python" ? PYTHON_SKIP_SUMMARY : method.summary)}
      language={language}
      draft={draft}
      onDraftChange={setDraft}
      buildPrompt={codeRequest => buildMethodPrompt(program, process, methodKey, draft, codeRequest, language)}
      onSave={handleSave}
      onClose={onClose}
    />
  );

}

// Takes a process and the key of one of its additional methods; returns
// the Conda environments or the Docker images of the process as data, or
// null for a method that takes no data.
function readEnvData(process: ProgramProcess, methodKey: MethodCodeKey): EnvData | null {
  // The Conda environments and the Docker images may be data instead of a
  // body, which they are by default; the model holds one or the other
  const methods = process.additionalMethods;
  if (methodKey === "condaEnvsCode") {
    return { kind: "conda", rows: methods.condaEnvs ?? [] };
  }
  if (methodKey === "dockerImgsCode") {
    return { kind: "docker", rows: methods.dockerImgs ?? [] };
  }
  return null;
}

// Takes a text whose code spans are written between backquotes; returns it
// with each span shown as code.
function renderCodeSpans(text: string) {
  return text.split("`").map((piece, i) => (
    i % 2 === 1 ? <code key={i}>{piece}</code> : <Fragment key={i}>{piece}</Fragment>
  ));
}
