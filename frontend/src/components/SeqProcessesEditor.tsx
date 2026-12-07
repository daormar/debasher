import { useCallback, useState } from "react";
import CodeMirror from "@uiw/react-codemirror";

import { useProgram } from "../store/ProgramContext";
import { fetchProcessNameProblem } from "../api/processApi";
import { languageExtensions, PROCESS_LANGUAGES } from "./codeLanguages";
import type { ProcessLanguage } from "../models/process";
import type {
  SeqAdditionalSpecs,
  SeqProcess,
  SeqProcessDraft,
  SeqProcessScheduler,
  SeqSpecTexts,
} from "../models/seqProcess";
import {
  createSeqProcess,
  findSeqProcessesProblem,
  applySeqProcessChanges,
  makeSeqProcessDraft,
  parseSeqProcessDraft,
} from "../models/seqProcess";
import Dialog, { DialogButtons, DialogError } from "./Dialog";

interface Props {
  onClose: () => void;
}

/**
 * The "Sequential processes" dialog: lists the sequential processes of the
 * program, adds, renames and removes them, and edits each one (its name,
 * description, specifications with its alias, and code). It edits a draft
 * of the whole list and hands it to the store when the user saves it.
 */
export default function SeqProcessesEditor({ onClose }: Props) {

  const { program, setSeqProcesses } = useProgram();

  // The fields of the specifications stay as typed until "Save" reads them
  // (see parseSeqProcessDraft): converted at each keystroke, "0.5" would
  // show "0" and end as "5"
  const [drafts, setDrafts] = useState<SeqProcessDraft[]>(() => program.seqProcesses.map(makeSeqProcessDraft));

  const [selectedId, setSelectedId] = useState<string | null>(
    program.seqProcesses[0]?.id ?? null
  );

  const [error, setError] = useState<string | null>(null);

  const [saving, setSaving] = useState(false);

  const selectedDraft = drafts.find(draft => draft.seqProcess.id === selectedId) ?? null;

  const selected = selectedDraft?.seqProcess ?? null;

  // Takes some fields of a sequential process; sets them on the selected one
  // of the draft, its code following a new name or language (see
  // applySeqProcessChanges)
  function update(changes: Partial<SeqProcess>) {
    setDrafts(current =>
      current.map(draft =>
        draft.seqProcess.id === selectedId
          ? { ...draft, seqProcess: applySeqProcessChanges(draft.seqProcess, changes) }
          : draft
      )
    );
  }

  // Takes a field of the specifications and the text typed in it; keeps the
  // text, as typed, on the selected sequential process of the draft
  function updateText(field: keyof SeqSpecTexts, text: string) {
    setDrafts(current =>
      current.map(draft =>
        draft.seqProcess.id === selectedId ? { ...draft, texts: { ...draft.texts, [field]: text } } : draft
      )
    );
  }

  // Takes some additional specifications; sets them on the selected
  // sequential process, the others kept
  function updateAdditionalSpecs(changes: Partial<SeqAdditionalSpecs>) {
    if (selected) {
      update({ additionalSpecs: { ...selected.additionalSpecs, ...changes } });
    }
  }

  // Takes the code typed; sets it on the selected sequential process. The
  // same function while the same sequential process is selected: a new one
  // at each render would reconfigure the editor (see languageExtensions).
  const handleCodeChange = useCallback(
    (value: string) =>
      setDrafts(current =>
        current.map(draft =>
          draft.seqProcess.id === selectedId
            ? { ...draft, seqProcess: applySeqProcessChanges(draft.seqProcess, { code: value }) }
            : draft
        )
      ),
    [selectedId]
  );

  // Adds to the draft a new sequential process named step<n>, n the first
  // number from the count of sequential processes plus one that no other one
  // has, and selects it
  function handleAdd() {
    let index = drafts.length + 1;
    const names = new Set(drafts.map(draft => draft.seqProcess.name));
    while (names.has(`step${index}`)) {
      index += 1;
    }
    const added = makeSeqProcessDraft(createSeqProcess(`step${index}`));
    setDrafts(current => [...current, added]);
    setSelectedId(added.seqProcess.id);
  }

  // Removes the selected sequential process from the draft and selects the
  // first one left
  function handleRemove() {
    if (!selected) {
      return;
    }
    const remaining = drafts.filter(draft => draft.seqProcess.id !== selected.id);
    setDrafts(remaining);
    setSelectedId(remaining[0]?.seqProcess.id ?? null);
  }

  // Reads the text of the specifications of the draft, checks it (the rules
  // of findSeqProcessesProblem, then the backend for the names new or
  // changed) and hands it to the store, which may ask to dissolve a group;
  // closes the dialog once the store takes it. A problem found is shown; a
  // dissolution declined leaves the dialog open.
  async function handleSave() {

    const parsed: SeqProcess[] = [];
    for (const draft of drafts) {
      const result = parseSeqProcessDraft(draft);
      if ("problem" in result) {
        setError(result.problem);
        return;
      }
      parsed.push(result.seqProcess);
    }

    const trimmed = parsed.map(seqProcess => ({ ...seqProcess, name: seqProcess.name.trim() }));

    const problem = findSeqProcessesProblem(
      trimmed,
      program.processes.map(process => process.name)
    );
    if (problem) {
      setError(problem);
      return;
    }

    setSaving(true);
    setError(null);

    try {
      // Only the names that changed or are new: the others were checked
      // when they were given
      const known = new Set(program.seqProcesses.map(seqProcess => seqProcess.name));
      for (const draft of trimmed) {
        const problem = known.has(draft.name) ? null : await fetchProcessNameProblem(draft.name);
        if (problem) {
          setError(`"${draft.name}" cannot name a sequential process, which takes the rules of a process name: ${problem}`);
          return;
        }
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to validate the names.");
      return;
    } finally {
      setSaving(false);
    }

    if (setSeqProcesses(trimmed)) {
      onClose();
    }

  }

  const fieldStyle = { display: "flex", flexDirection: "column" as const, gap: 2 };

  return (

    <Dialog
      title="Sequential processes"
      style={{ width: "80%", maxWidth: 1100, maxHeight: "90vh", overflow: "auto" }}
    >

      <p style={{ margin: 0, color: "#555" }}>
        Code that a process runs as a step with <code>debasher::seq_execute</code>.
        Renaming or removing one does not change the calls that name it.
      </p>

      <div style={{ display: "flex", gap: 12, minHeight: 420 }}>

        {/* The list ends where the code editor does: its buttons sit above
            it, so that only Cancel and Save are below both. */}
        <div style={{ width: 200, display: "flex", flexDirection: "column", gap: 4 }}>

          <div style={{ display: "flex", gap: 4 }}>
            <button onClick={handleAdd}>Add</button>
            <button onClick={handleRemove} disabled={!selected}>Remove</button>
          </div>

          <ul
            aria-label="Sequential processes"
            style={{ listStyle: "none", margin: 0, padding: 0, border: "1px solid #ccc", flex: 1, overflow: "auto" }}
          >
            {drafts.map(({ seqProcess: draft }) => (
              <li key={draft.id}>
                <button
                  onClick={() => setSelectedId(draft.id)}
                  style={{
                    width: "100%",
                    textAlign: "left",
                    border: "none",
                    background: draft.id === selectedId ? "#e0ecff" : "transparent",
                    padding: "4px 6px",
                  }}
                >
                  {draft.name || "(no name)"}
                  {draft.groupSource ? ` [${draft.groupSource.programName}]` : ""}
                </button>
              </li>
            ))}
          </ul>

        </div>

        {selected && selectedDraft ? (

          <div style={{ flex: 1, display: "flex", flexDirection: "column", gap: 6 }}>

            <label style={fieldStyle}>
              Name
              <input
                value={selected.name}
                onChange={event => update({ name: event.target.value })}
              />
            </label>

            <label style={fieldStyle}>
              Description
              <input
                value={selected.description}
                onChange={event => update({ description: event.target.value })}
              />
            </label>

            <div style={{ display: "flex", gap: 8 }}>
              <label style={fieldStyle}>
                Scheduler of its steps
                <select
                  value={selected.additionalSpecs.sched ?? ""}
                  title="Where debasher::seq_execute runs its steps: in the shell of the task, or on Slurm through srun"
                  onChange={event =>
                    updateAdditionalSpecs({ sched: (event.target.value || undefined) as SeqProcessScheduler | undefined })
                  }
                  style={{ width: 170 }}
                >
                  <option value="">Not set (built-in)</option>
                  <option value="BUILTIN">BUILTIN</option>
                  <option value="SLURM">SLURM</option>
                </select>
              </label>
              <label style={fieldStyle}>
                CPUs
                <input
                  value={selectedDraft.texts.cpus}
                  onChange={event => updateText("cpus", event.target.value)}
                  style={{ width: 80 }}
                />
              </label>
              <label style={fieldStyle}>
                Memory (MB)
                <input
                  value={selectedDraft.texts.mem}
                  onChange={event => updateText("mem", event.target.value)}
                  style={{ width: 100 }}
                />
              </label>
              <label style={fieldStyle}>
                Time
                <input
                  value={selectedDraft.texts.time}
                  placeholder="hh:mm:ss"
                  onChange={event => updateText("time", event.target.value)}
                  style={{ width: 100 }}
                />
              </label>
            </div>

            <div style={{ display: "flex", gap: 8 }}>
              <label style={fieldStyle}>
                Alias
                <input
                  value={selectedDraft.texts.alias}
                  onChange={event => updateText("alias", event.target.value)}
                />
              </label>
              <label style={fieldStyle}>
                External alias
                <input
                  value={selectedDraft.texts.externalAlias}
                  onChange={event => updateText("externalAlias", event.target.value)}
                />
              </label>
              <label style={{ ...fieldStyle, flex: 1 }}>
                Option map of the alias
                <input
                  value={selectedDraft.texts.aliasOptMap}
                  placeholder="-old:-new,..."
                  onChange={event => updateText("aliasOptMap", event.target.value)}
                />
              </label>
            </div>

            <label style={fieldStyle}>
              Language
              <select
                value={selected.language}
                onChange={event => update({ language: event.target.value as ProcessLanguage })}
                style={{ width: 140 }}
              >
                {PROCESS_LANGUAGES.map(({ value, label }) => (
                  <option key={value} value={value}>{label}</option>
                ))}
              </select>
            </label>

            {selectedDraft.texts.alias.trim() || selectedDraft.texts.externalAlias.trim() ? (
              <p style={{ margin: 0, color: "#555" }}>
                An alias runs the code it names: its own code is not used.
              </p>
            ) : (
              // The editor takes the height that the fields leave, so that it
              // ends where the list does.
              <div style={{ border: "1px solid #ccc", flex: 1, minHeight: 240 }}>
                <CodeMirror
                  value={selected.code}
                  height="100%"
                  style={{ height: "100%" }}
                  extensions={languageExtensions(selected.language)}
                  onChange={handleCodeChange}
                />
              </div>
            )}

          </div>

        ) : (

          <p style={{ flex: 1, color: "#555" }}>
            The program has no sequential processes.
          </p>

        )}

      </div>

      <DialogError message={error} />

      <DialogButtons>

        <button onClick={onClose}>
          Cancel
        </button>

        <button onClick={handleSave} disabled={saving}>
          Save
        </button>

      </DialogButtons>

    </Dialog>

  );

}
