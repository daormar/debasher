import { useCallback, useEffect, useMemo, useState } from "react";
import CodeMirror from "@uiw/react-codemirror";

import { useProgram } from "../store/ProgramContext";
import { languageExtensions } from "./codeLanguages";
import type { ProgramProcess } from "../models/process";
import type { NodeCode, NodeHookPart, NodeKind } from "../models/node";
import {
  NODE_CODE_PARTS,
  NODE_HOOKS,
  makeEmptyNodeCode,
  describeHookNote,
  describeInheritedHook,
  inheritsHooks,
  getNodeClassName,
} from "../models/node";
import { getInheritedHooks, getNodeReference } from "../api/processApi";
import { buildNodeCodePrompt, offersNodeCodePrompt } from "../models/nodeCodePrompt";
import Dialog, { DialogButtons } from "./Dialog";
import CodePromptPanel, { CodePromptButton } from "./CodePromptPanel";

// The height of the parts and the editor, the same for every part, and that
// of the inherited code of a hook, which scrolls within it.
const EDITOR_AREA_HEIGHT = "min(560px, 65vh)";
const INHERITED_CODE_HEIGHT = 150;

interface Props {
  process: ProgramProcess;
  onClose: () => void;
}

type Part = keyof NodeCode;

/**
 * Takes a process of a resident program and what to do on close; shows the
 * node code editor: the code of its node, edited part by part (the node
 * preamble, the class body and one body for each hook), each without the
 * indentation that script generation adds, and saved into the store on Save.
 */
export default function NodeCodeEditor({ process, onClose }: Props) {

  const { program, setNodeCode } = useProgram();
  // The hooks of the state are never called in a non-durable program (see
  // "The non-durable mode" in doc/design_doc_resident.md)
  const durable = program.durability !== "non-durable";

  const kind: NodeKind = process.nodeKind ?? "FBPProcess";

  const className = getNodeClassName(process.name);

  const [draft, setDraft] =
    useState<NodeCode>(() => ({ ...makeEmptyNodeCode(), ...process.nodeCode }));

  const [part, setPart] =
    useState<Part>("classBody");

  // One function for each part, which keeps its identity across renders:
  // a new one at each render would reconfigure the editor (see
  // languageExtensions).
  const handleCodeChange = useCallback(
    (value: string) => setDraft(current => ({ ...current, [part]: value })),
    [part]
  );

  // The code of the hooks that the node inherits from its class (a
  // ProgramLauncher, a DirectoryWatcher), read from the runtime library and
  // shown read only below the hook, and why it could not be read, if it
  // could not.
  const [inherited, setInherited] =
    useState<{ hooks: Partial<Record<NodeHookPart, string>>; error: string | null } | null>(null);

  useEffect(() => {
    if (!inheritsHooks(kind)) {
      return;
    }
    let current = true;
    getInheritedHooks(kind)
      .then(result => { if (current) setInherited(result); })
      .catch(err => {
        if (current) setInherited({ hooks: {}, error: err instanceof Error ? err.message : String(err) });
      });
    return () => { current = false; };
  }, [kind]);

  const parts: { part: Part; label: string; note?: string }[] = NODE_CODE_PARTS.map(({ part: p, label }) => {
    const hook = NODE_HOOKS.find(h => h.part === p);
    return {
      part: p,
      label,
      note: hook === undefined ? undefined : describeHookNote(kind, hook.part, durable),
    };
  });

  const hook = NODE_HOOKS.find(h => h.part === part);

  const showsInherited = hook !== undefined && inheritsHooks(kind);

  const inheritedCode = hook ? inherited?.hooks[hook.part] : undefined;

  // What script generation writes before the part being edited (the import
  // of the node kind, the class declaration, the signature of the hook),
  // shown read only above the editor so that the part reads in its place:
  // the class is named after the process, so the user never writes it.
  const context = describeGeneratedContext(part, kind, className, hook?.signature);

  function handleSave() {
    setNodeCode(process.id, draft);
    onClose();
  }

  // The prompt panel, as in the code editor of a process, with the
  // reference of the runtime library, read once the panel first opens.
  const [isPromptOpen, setPromptOpen] = useState(false);

  // State of the dialog: it empties when the dialog closes
  const [codeRequest, setCodeRequest] = useState("");

  // The node reference, or why it could not be read; null until read
  const [reference, setReference] =
    useState<{ reference: string; error: string | null } | null>(null);

  useEffect(() => {
    // Read only when the panel opens, and only once: a dialog that never
    // opens the panel asks the backend for nothing
    if (!isPromptOpen || reference !== null) {
      return;
    }
    // A reply that arrives after the dialog closed is dropped
    let current = true;
    getNodeReference(kind)
      .then(result => { if (current) setReference(result); })
      .catch(err => {
        // A failure becomes part of the code prompt, which says so and keeps
        // the rest, rather than an error of the dialog
        if (current) setReference({ reference: "", error: err instanceof Error ? err.message : String(err) });
      });
    return () => { current = false; };
  }, [isPromptOpen, reference, kind]);

  // Composed again only when the drafts, the request or what was read
  // change, not at every render of the editor; until the reference
  // arrives, the panel says that it is being read
  const codePrompt = useMemo(
    () => isPromptOpen && reference !== null
      ? buildNodeCodePrompt(program, process, draft, codeRequest, {
          reference: reference.reference,
          referenceError: reference.error,
          inherited: inherited?.hooks ?? {},
          inheritedError: inherited?.error ?? null,
        })
      : "Reading the runtime library...",
    [isPromptOpen, reference, program, process, draft, codeRequest, inherited]
  );

  return (

    <Dialog
      title={`Node code: ${process.name} (${kind})`}
      titleControls={
        offersNodeCodePrompt(kind) && (
          <CodePromptButton isOpen={isPromptOpen} onToggle={() => setPromptOpen(open => !open)} />
        )
      }
      style={{ width: isPromptOpen ? "95%" : "80%", maxWidth: isPromptOpen ? 1700 : 1100 }}
    >

      {/* One height for every part, so that switching parts never resizes
          the window: the editor takes what the other blocks leave, and
          each block scrolls within it. */}
      <div style={{ display: "flex", gap: 12, height: EDITOR_AREA_HEIGHT }}>

        <nav
          style={{
            width: 220,
            display: "flex",
            flexDirection: "column",
            gap: 4,
            overflowY: "auto",
          }}
        >

          {parts.map(({ part: p, label, note }) => (
            <button
              key={p}
              onClick={() => setPart(p)}
              style={{
                textAlign: "left",
                fontWeight: p === part ? "bold" : undefined,
                background: p === part ? "#e8eefc" : undefined,
              }}
            >
              {label}
              {draft[p].trim() ? " •" : ""}
              {note && (
                <span style={{ display: "block", color: "#666", fontSize: 11, fontWeight: "normal" }}>
                  {note}
                </span>
              )}
            </button>
          ))}

        </nav>

        <div style={{ flex: 1, minWidth: 0, display: "flex", flexDirection: "column", gap: 4 }}>

          {/* Above the declaration, which reads on with the body below it. */}
          {showsInherited && (
            <div data-testid="inherited-note" style={{ color: "#555", fontSize: 12 }}>
              {describeInheritedHook(kind, hook.name, hook.signature, draft[part].trim() !== "")}
            </div>
          )}

          <pre
            style={{
              margin: 0,
              padding: "6px 8px",
              background: "#f4f4f4",
              color: "#666",
              border: "1px solid #ddd",
              fontSize: 13,
            }}
          >
            {context}
          </pre>

          <div style={{ flex: 1, minHeight: 0, border: "1px solid #ccc" }}>

            <CodeMirror

              key={part}

              value={draft[part]}

              height="100%"

              style={{ height: "100%" }}

              extensions={languageExtensions("python")}

              onChange={handleCodeChange}

            />

          </div>

          <div style={{ color: "#666", fontSize: 12 }}>
            {describePartHelp(part)}
          </div>

          {showsInherited && (
            <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
              <div style={{ color: "#666", fontSize: 12 }}>
                Inherited from {kind}, read only:
              </div>
              <pre
                data-testid="inherited-code"
                style={{
                  margin: 0,
                  padding: "6px 8px",
                  height: INHERITED_CODE_HEIGHT,
                  boxSizing: "border-box",
                  overflow: "auto",
                  background: "#f7f7f7",
                  color: "#888",
                  border: "1px dashed #ccc",
                  fontSize: 12,
                }}
              >
                {describeInheritedCode(inherited, inheritedCode, kind, hook.name)}
              </pre>
            </div>
          )}

        </div>

        {isPromptOpen && (
          <CodePromptPanel
            prompt={codePrompt}
            request={codeRequest}
            onRequestChange={setCodeRequest}
            pasteHint="Paste the code of each part of the answer into its part."
          />
        )}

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

// Takes a part of the code of a node, the node kind, the class name and the
// signature of the hook of the part, if it is one; returns what script
// generation writes before the part.
function describeGeneratedContext(part: Part, kind: NodeKind, className: string, signature?: string): string {
  if (part === "preamble") {
    return `from debasher_runtime_lib import ${kind}`;
  }
  if (signature) {
    return `class ${className}(${kind}):\n    ${signature}`;
  }
  return `class ${className}(${kind}):`;
}

// Takes a part of the code of a node; returns what the editor says below it
// of what the part holds.
function describePartHelp(part: Part): string {
  if (part === "classBody") {
    return "Class attributes, the constructor, which gives the node state its first value, and helper methods. " +
      "The ports of the node come from its options: the class never declares them.";
  }
  if (part === "preamble") {
    return "Imports, helper functions and constants, before the class.";
  }
  return "The body of the hook, without its signature. An empty body leaves the hook out.";
}

// Takes what was read of the hooks that the node inherits (null while it is
// read), the code of the hook of the part, the node kind and the name of the
// hook; returns what the editor shows of the inherited code.
function describeInheritedCode(
  inherited: { error: string | null } | null,
  inheritedCode: string | undefined,
  kind: NodeKind,
  hookName: string,
): string {
  if (inherited === null) {
    return "Reading...";
  }
  if (inherited.error) {
    return `The inherited code could not be read: ${inherited.error}`;
  }
  return inheritedCode ?? `${kind} does not define ${hookName}.`;
}
