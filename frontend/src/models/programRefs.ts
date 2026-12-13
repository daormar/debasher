import type { EdgeDisplay, ProgramEdge } from "./edge";
import type { NodeInfo, NodeKind } from "./node";
import type { ProgramOption } from "./option";
import { createOption, getOptionDirection } from "./option";
import type { Position } from "./position";
import type { ProcessInfo, ProgramProcess } from "./process";
import { createProcess } from "./process";
import type { ExecutionOptions, Program } from "./program";
import type { EditOp, OptionChanges, ProcessChanges, ProgramFields } from "./programEdits";
import { applyEdit } from "./programEdits";
import type { SeqProcess } from "./seqProcess";
import { createSeqProcess, applySeqProcessChanges } from "./seqProcess";

// Edits written with names instead of ids, as an agent writes them: a process
// or a sequential process by its name, an option by its process and its
// label, and an edge by its two ends. resolveNamedEdits turns them into edits
// (see programEdits.ts): it replaces each name by an id, and builds, with new
// ids, what the edits add (a process with what the library brings, the
// direction of a new label, the whole list of sequential processes). The only
// check it makes is on the names: each one has to name exactly one process,
// option or edge, and a name that names none, or an option label that two
// options share, is refused. Whether the edits are allowed is for
// validateEdits. A named edit gives, of a field that holds an object, such as
// the computational specifications of a process, only what it changes.

// One end of an edge: a process and the label of one of its options.
export interface OptionRef {
  process: string;
  option: string;
}

// The fields of an option that a named edit sets: its label and direction
// are given apart, and the option whose value gives the count of a fanout
// family is named by its label.
export type NamedOptionFields = Omit<OptionChanges, "label" | "direction" | "countSourceOptionId"> & {
  countSource?: string;
};

// The fields of a process that hold an object, of which a named edit gives
// only the fields that it changes: the rest keep their values.
const NESTED_PROCESS_FIELDS = [
  "optionsHandler",
  "computationalSpecs",
  "additionalSpecs",
  "additionalMethods",
  "nodeCode",
] as const;

type NestedProcessField = typeof NESTED_PROCESS_FIELDS[number];

// What a named edit may change in a process: its options, position and
// group are changed by edits of their own.
export type NamedProcessChanges =
  Omit<ProcessChanges, "options" | "position" | "groupSource" | NestedProcessField> &
  { [Field in NestedProcessField]?: Partial<NonNullable<ProgramProcess[Field]>> };

// The same for a sequential process, whose name is given apart.
const NESTED_SEQ_PROCESS_FIELDS = ["computationalSpecs", "additionalSpecs"] as const;

type NestedSeqProcessField = typeof NESTED_SEQ_PROCESS_FIELDS[number];

export type NamedSeqProcessChanges =
  Partial<Omit<SeqProcess, "id" | "name" | "groupSource" | NestedSeqProcessField>> &
  { [Field in NestedSeqProcessField]?: Partial<SeqProcess[Field]> };

// Takes the current value of an object, the changes to it and its fields that
// hold an object; returns the changes, with each of those fields merged into
// the value that `current` holds.
function mergeNestedFields<T extends object>(
  current: T,
  changes: object,
  fields: readonly (keyof T)[]
): Partial<T> {
  const merged: Partial<T> = { ...changes };
  for (const field of fields) {
    const change = (changes as Partial<T>)[field];
    if (change !== undefined) {
      merged[field] = { ...current[field], ...change };
    }
  }
  return merged;
}

// The fields of the program that a named edit sets.
export type NamedProgramFields = Omit<ProgramFields, "executionOptions"> & {
  executionOptions?: Partial<ExecutionOptions>;
};

export type NamedEdit =
  | { op: "setProgramFields"; changes: NamedProgramFields }
  | { op: "setEnvVar"; name: string; value: string }
  | {
      op: "addProcess";
      name: string;
      // What the library brings for the name, or, in a resident program,
      // the node kind of the new process or what the module that defines
      // the node brings (see createProcess).
      info?: ProcessInfo | null;
      nodeKind?: NodeKind;
      nodeInfo?: NodeInfo;
      changes?: NamedProcessChanges;
      options?: ({ label: string } & NamedOptionFields)[];
      position?: Position;
    }
  | { op: "removeProcess"; process: string }
  | { op: "moveProcess"; process: string; position: Position }
  | { op: "updateProcess"; process: string; changes: NamedProcessChanges }
  | { op: "addOption"; process: string; label: string; fields?: NamedOptionFields }
  | { op: "updateOption"; process: string; option: string; changes: NamedOptionFields & { label?: string } }
  | { op: "removeOption"; process: string; option: string }
  | { op: "connect"; from: OptionRef; to: OptionRef; display?: EdgeDisplay }
  | { op: "disconnect"; from: OptionRef; to: OptionRef }
  | { op: "setConnectionDisplay"; from: OptionRef; to: OptionRef; display: EdgeDisplay }
  | { op: "addSeqProcess"; name: string; changes?: NamedSeqProcessChanges }
  | { op: "updateSeqProcess"; name: string; changes: NamedSeqProcessChanges & { name?: string } }
  | { op: "removeSeqProcess"; name: string };

// The named edit of one kind, such as "addProcess".
type NamedEditOf<Op extends NamedEdit["op"]> = Extract<NamedEdit, { op: Op }>;

export type Resolution = { edits: EditOp[] } | { error: string };

class NameError extends Error {}

// Takes a program and a name; returns the process of that name. Throws a
// NameError when there is none.
function getProcessNamed(program: Program, name: string): ProgramProcess {
  const process = program.processes.find(candidate => candidate.name === name);
  if (!process) {
    throw new NameError(`There is no process named "${name}".`);
  }
  return process;
}

// Takes a process and a label; returns the option with that label, compared
// without the blanks around it. Throws a NameError when no option, or more than
// one, has it.
function getOptionLabeled(process: ProgramProcess, label: string): ProgramOption {
  const matches = process.options.filter(option => option.label.trim() === label.trim());
  if (matches.length === 0) {
    throw new NameError(`Process "${process.name}" has no option labeled ${label}.`);
  }
  if (matches.length > 1) {
    throw new NameError(
      `Process "${process.name}" has more than one option labeled ${label}: relabel them in the editor first.`
    );
  }
  return matches[0];
}

// Takes a program and a name; returns the sequential process of that name.
// Throws a NameError when there is none.
function getSeqProcessNamed(program: Program, name: string): SeqProcess {
  const seqProcess = program.seqProcesses.find(candidate => candidate.name === name);
  if (!seqProcess) {
    throw new NameError(`There is no sequential process named "${name}".`);
  }
  return seqProcess;
}

// Takes a process (null while it does not exist yet) and the fields of a named
// option; returns the fields of the option, with the count source named by its
// label resolved to the id of that option of the process, or taken away when
// the label is empty. Throws a NameError when the label names no option.
function resolveOptionFields(process: ProgramProcess | null, fields: NamedOptionFields): OptionChanges {
  const { countSource, ...rest } = fields;
  if (countSource === undefined) {
    return rest;
  }
  // No count source option: the family counts the tasks of the process
  // at the other end of its connections
  if (countSource === "") {
    return { ...rest, countSourceOptionId: undefined };
  }
  if (!process) {
    throw new NameError(`The count source ${countSource} names an option of a process that does not exist yet.`);
  }
  return { ...rest, countSourceOptionId: getOptionLabeled(process, countSource).id };
}

// Takes a program and one end of an edge; returns the process and the option
// that it names. Throws a NameError when a name matches nothing.
function getOptionRef(program: Program, ref: OptionRef): { process: ProgramProcess; option: ProgramOption } {
  const process = getProcessNamed(program, ref.process);
  return { process, option: getOptionLabeled(process, ref.option) };
}

// Takes a program and the two ends of a connection; returns that connection.
// Throws a NameError when a name matches nothing or no connection joins the two
// ends.
function findEdgeBetween(program: Program, from: OptionRef, to: OptionRef): ProgramEdge {
  const source = getOptionRef(program, from);
  const target = getOptionRef(program, to);
  const edge = program.edges.find(candidate =>
    candidate.sourceProcessId === source.process.id &&
    candidate.sourceOptionId === source.option.id &&
    candidate.targetProcessId === target.process.id &&
    candidate.targetOptionId === target.option.id
  );
  if (!edge) {
    throw new NameError(
      `There is no connection from "${from.process}" ${from.option} to "${to.process}" ${to.option}.`
    );
  }
  return edge;
}

// Takes a sequential process and the changes of a named edit; returns the
// sequential process with them, its fields that hold an object merged.
function applyNamedSeqProcessChanges(seqProcess: SeqProcess, changes: NamedSeqProcessChanges): SeqProcess {
  return applySeqProcessChanges(seqProcess, mergeNestedFields(seqProcess, changes, NESTED_SEQ_PROCESS_FIELDS));
}

// Takes the options that a new process starts with, the named options of its
// addProcess edit and a function that gives new ids; returns, for each named
// option, the option that it fills: the option of the same label that the
// process starts with (the options of a library process, or those that the
// class of a node relies on, see makeStandardNodeOptions), or a new one.
// Throws a NameError when two named options give one label.
function matchStartingOptions(
  starting: ProgramOption[],
  namedOptions: { label: string }[],
  newId: () => string
): ProgramOption[] {
  // Two named options of one label would fill one option, and the fields of
  // the second would be lost
  const seen = new Set<string>();
  for (const { label } of namedOptions) {
    if (seen.has(label.trim())) {
      throw new NameError(`The options of the new process give the label ${label.trim()} twice: give each label once, with all its fields in one option.`);
    }
    seen.add(label.trim());
  }
  return namedOptions.map(
    ({ label }) => starting.find(option => option.label === label) ?? createOption(newId(), label)
  );
}

// Takes a process that holds every option, the options that the named options
// fill (in their order) and the named options; returns the options of the
// process, each filled one with the fields of its named option.
function fillNamedOptions(
  process: ProgramProcess,
  filled: ProgramOption[],
  namedOptions: ({ label: string } & NamedOptionFields)[]
): ProgramOption[] {
  return process.options.map(option => {
    const index = filled.indexOf(option);
    if (index === -1) {
      return option;
    }
    const { label: _label, ...fields } = namedOptions[index];
    return { ...option, ...resolveOptionFields(process, fields) };
  });
}

// Takes an addProcess named edit and a function that gives new ids; returns
// the process that it adds, with what the library brings and the named
// options. Throws a NameError when a count source names no option.
function resolveAddProcess(named: NamedEditOf<"addProcess">, newId: () => string): ProgramProcess {
  const process = createProcess(
    newId(), named.name, { info: named.info, nodeKind: named.nodeKind, nodeInfo: named.nodeInfo }, newId
  );
  const namedOptions = named.options ?? [];
  const filled = matchStartingOptions(process.options, namedOptions, newId);
  const draft: ProgramProcess = {
    ...process,
    ...mergeNestedFields(process, named.changes ?? {}, NESTED_PROCESS_FIELDS),
    position: named.position ?? process.position,
    options: [...process.options, ...filled.filter(option => !process.options.includes(option))],
  };
  // The fields go in once every option exists, so that a count source
  // may name an option added with it.
  return { ...draft, options: fillNamedOptions(draft, filled, namedOptions) };
}

// Takes a program and an updateProcess named edit; returns its edit, the
// fields that hold an object merged into those of the process. Throws a
// NameError when the process does not exist.
function resolveUpdateProcess(program: Program, named: NamedEditOf<"updateProcess">): EditOp {
  const process = getProcessNamed(program, named.process);
  return {
    op: "updateProcess",
    processId: process.id,
    changes: mergeNestedFields(process, named.changes, NESTED_PROCESS_FIELDS),
  };
}

// Takes a program and an updateOption named edit; returns its edit. Throws a
// NameError when a name matches nothing.
function resolveUpdateOption(program: Program, named: NamedEditOf<"updateOption">): EditOp {
  const { process, option } = getOptionRef(program, { process: named.process, option: named.option });
  const { label, ...fields } = named.changes;
  const changes = resolveOptionFields(process, fields);
  return {
    op: "updateOption",
    processId: process.id,
    optionId: option.id,
    // A new label brings the direction that follows from it.
    changes: label === undefined ? changes : { ...changes, label, direction: getOptionDirection(label) },
  };
}

// Takes a program, a named edit of a sequential process and a function that
// gives new ids; returns the whole list of sequential processes that the
// named edit leaves. Throws a NameError when the sequential process to change
// or remove does not exist.
function resolveSeqProcesses(
  program: Program,
  named: NamedEditOf<"addSeqProcess" | "updateSeqProcess" | "removeSeqProcess">,
  newId: () => string
): SeqProcess[] {
  switch (named.op) {
    case "addSeqProcess":
      return [
        ...program.seqProcesses,
        applyNamedSeqProcessChanges(createSeqProcess(named.name, newId()), named.changes ?? {}),
      ];
    case "updateSeqProcess": {
      const seqProcess = getSeqProcessNamed(program, named.name);
      return program.seqProcesses.map(candidate =>
        candidate === seqProcess ? applyNamedSeqProcessChanges(candidate, named.changes) : candidate
      );
    }
    case "removeSeqProcess": {
      const seqProcess = getSeqProcessNamed(program, named.name);
      return program.seqProcesses.filter(candidate => candidate !== seqProcess);
    }
  }
}

// Takes a program, a named edit and a function that gives new ids; returns the
// edit that the named edit stands for in the program. Throws a NameError at a
// name that matches nothing.
function resolveOne(program: Program, named: NamedEdit, newId: () => string): EditOp {
  switch (named.op) {
    case "setProgramFields":
      return { op: "setProgramFields", changes: mergeNestedFields(program, named.changes, ["executionOptions"]) };
    case "setEnvVar":
      return named;
    case "addProcess":
      return { op: "addProcess", process: resolveAddProcess(named, newId) };
    case "removeProcess":
      return { op: "removeProcess", processId: getProcessNamed(program, named.process).id };
    case "moveProcess":
      return { op: "moveProcess", processId: getProcessNamed(program, named.process).id, position: named.position };
    case "updateProcess":
      return resolveUpdateProcess(program, named);
    case "addOption": {
      const process = getProcessNamed(program, named.process);
      const option = createOption(newId(), named.label, resolveOptionFields(process, named.fields ?? {}));
      return { op: "addOption", processId: process.id, option };
    }
    case "updateOption":
      return resolveUpdateOption(program, named);
    case "removeOption": {
      const { process, option } = getOptionRef(program, { process: named.process, option: named.option });
      return { op: "removeOption", processId: process.id, optionId: option.id };
    }
    case "connect": {
      const source = getOptionRef(program, named.from);
      const target = getOptionRef(program, named.to);
      return {
        op: "connect",
        edge: {
          id: newId(),
          sourceProcessId: source.process.id,
          sourceOptionId: source.option.id,
          targetProcessId: target.process.id,
          targetOptionId: target.option.id,
          ...(named.display ? { display: named.display } : {}),
        },
      };
    }
    case "disconnect":
      return { op: "disconnect", edgeId: findEdgeBetween(program, named.from, named.to).id };
    case "setConnectionDisplay":
      return { op: "setEdgeDisplay", edgeIds: [findEdgeBetween(program, named.from, named.to).id], display: named.display };
    case "addSeqProcess":
    case "updateSeqProcess":
    case "removeSeqProcess":
      return { op: "setSeqProcesses", seqProcesses: resolveSeqProcesses(program, named, newId) };
  }
}

/**
 * Takes a program, named edits and a function that gives new ids; returns the
 * edits that the named edits stand for, each resolved against the program that
 * the edits before it leave, so that an edit may name what an earlier one
 * added; or the error of the first name that matches nothing, with the position
 * of its edit.
 */
export function resolveNamedEdits(program: Program, named: NamedEdit[], newId: () => string): Resolution {
  const edits: EditOp[] = [];
  let current = program;
  for (const [index, namedEdit] of named.entries()) {
    try {
      const edit = resolveOne(current, namedEdit, newId);
      edits.push(edit);
      current = applyEdit(current, edit);
    } catch (err) {
      if (err instanceof NameError) {
        return { error: `Edit ${index + 1} (${namedEdit.op}): ${err.message}` };
      }
      throw err;
    }
  }
  return { edits };
}
