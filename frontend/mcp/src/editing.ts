import { DigestConflict } from "../../src/api/digestConflict";
import { validateEdits } from "../../src/models/editValidation";
import type { NodeInfo } from "../../src/models/node";
import type { ProcessInfo } from "../../src/models/process";
import type { Program } from "../../src/models/program";
import type { EditOp, TouchedGroups } from "../../src/models/programEdits";
import { applyEdit, applyEdits, dissolveGroups, findGroupsTouchedBy, normalizeProgram } from "../../src/models/programEdits";
import { findNextFreePosition } from "../../src/models/programLayout";
import type { NamedEdit } from "../../src/models/programRefs";
import { resolveNamedEdits } from "../../src/models/programRefs";
import type { Backend } from "./backend";
import { describeChanges } from "./describe";

// An edit of a program from an agent, with the steps that the store takes
// and an answer in place of each of its dialogs (see "Edits from an agent"
// in doc/design_doc_webui.md).

// A call that the MCP server refuses, with the reason for the agent.
export class Refusal extends Error {}

// What an MCP tool answers: text for the model, and, for a proposal, the
// edits it stands for, as data for a client that applies them.
export interface Answer {
  text: string;
  structured?: Record<string, unknown>;
}

export interface EditCall {
  // Answer with a proposal, and save nothing.
  dryRun?: boolean;
  // Dissolve the groups of processes added with another program that the
  // edits touch, rather than refuse them.
  detachGroups?: boolean;
}

// Takes the backend and a home directory; returns the program saved there,
// normalized as the store holds it once loaded.
export async function loadProgram(backend: Backend, homeDir: string): Promise<Program> {
  return normalizeProgram(await backend.loadProgram(homeDir));
}

// An addProcess named edit.
type NamedAddProcess = Extract<NamedEdit, { op: "addProcess" }>;

/**
 * Takes the backend, the program and the named edits; returns the named edits
 * with what the library brings for each process that they add, as the dialog
 * that names a new process takes it. Throws a Refusal when the library of the
 * preamble cannot be read, and, in a resident program, for a new node that no
 * module defines and that gives no node kind, or whose node kind is not that
 * of the module.
 */
async function addLibraryInfo(backend: Backend, program: Program, named: NamedEdit[]): Promise<NamedEdit[]> {

  const adds = named.filter(
    (edit): edit is NamedAddProcess => edit.op === "addProcess" && !edit.info && !edit.nodeInfo
  );

  if (adds.length === 0) {
    return named;
  }

  if (program.programType === "resident") {
    const nodeInfos = await findNodeInfos(backend, program, adds);
    return attachLibraryInfo(named, nodeInfos, nodeInfo => ({ nodeInfo }));
  }

  const infos = await findProcessInfos(backend, program, adds);
  return attachLibraryInfo(named, infos, info => ({ info }));

}

// Takes the backend, a resident program and the addProcess edits; returns the
// node that a module of the preamble defines for each of their names. Throws a
// Refusal when the preamble cannot be read, for a name that no module defines
// and that gives no node kind, and for a node kind other than the module's.
async function findNodeInfos(
  backend: Backend,
  program: Program,
  adds: NamedAddProcess[]
): Promise<Map<string, NodeInfo>> {
  const { preamble, envVars } = program;
  const suggested = new Set((await readLibrary(() => backend.suggestNodes(preamble, envVars))).map(node => node.name));
  const nodeInfos = new Map<string, NodeInfo>();
  for (const edit of adds) {
    if (!suggested.has(edit.name)) {
      // A node that no module defines is made from its node kind alone
      if (!edit.nodeKind) {
        throw new Refusal(
          `No module of the preamble defines a node named "${edit.name}": give the node kind of the new node.`
        );
      }
      continue;
    }
    // A node that a module defines comes with what the module brings, as
    // the dialog adds it, whatever node kind the call gives
    const info = await backend.getNodeInfo(preamble, envVars, edit.name);
    if (edit.nodeKind && edit.nodeKind !== info.nodeKind) {
      throw new Refusal(
        `Node "${edit.name}" of the preamble is a ${info.nodeKind}, not a ${edit.nodeKind}: leave out nodeKind, or give the new node another name.`
      );
    }
    nodeInfos.set(edit.name, info);
  }
  return nodeInfos;
}

// Takes the backend, a general program and the addProcess edits; returns the
// process that a module of the preamble defines for each of their names.
// Throws a Refusal when the preamble cannot be read.
async function findProcessInfos(
  backend: Backend,
  program: Program,
  adds: NamedAddProcess[]
): Promise<Map<string, ProcessInfo | null>> {
  const { preamble, envVars } = program;
  const suggested = new Set(await readLibrary(() => backend.suggestProcessNames(preamble, envVars)));
  const infos = new Map<string, ProcessInfo | null>();
  for (const edit of adds) {
    if (suggested.has(edit.name)) {
      infos.set(edit.name, await readLibrary(() => backend.getProcessInfo(preamble, envVars, edit.name)));
    }
  }
  return infos;
}

// Takes a request to the library of the preamble; returns what it returns.
// Throws a Refusal with the error of the backend when it fails, where the
// editor would add the process empty: the agent would not see it.
async function readLibrary<T>(request: () => Promise<T>): Promise<T> {
  try {
    return await request();
  } catch (err) {
    // The error of the backend says why ("The preamble cannot be read: ...")
    throw new Refusal(`Cannot add the process: ${err instanceof Error ? err.message : String(err)}`);
  }
}

// Takes the named edits, what the library has for each name and how to put it
// into an addProcess edit; returns the named edits with it put in.
function attachLibraryInfo<T>(
  named: NamedEdit[],
  found: Map<string, T>,
  makeFields: (value: T) => Partial<NamedAddProcess>
): NamedEdit[] {
  return named.map(edit =>
    edit.op === "addProcess" && found.has(edit.name) ? { ...edit, ...makeFields(found.get(edit.name) as T) } : edit
  );
}

// Takes named edits; returns the names that they give to a process or a
// sequential process.
function listNewNames(named: NamedEdit[]): string[] {
  return named.flatMap(edit => {
    switch (edit.op) {
      case "addProcess":
      case "addSeqProcess":
        return [edit.name];
      case "updateProcess":
      case "updateSeqProcess":
        return edit.changes.name === undefined ? [] : [edit.changes.name];
      default:
        return [];
    }
  });
}

// Takes the backend and the named edits; returns once the engine accepts every
// name that they give to a process or a sequential process. Throws a Refusal
// at the first name it does not accept, with the reason.
async function checkNamesWithEngine(backend: Backend, named: NamedEdit[]): Promise<void> {
  for (const name of new Set(listNewNames(named).map(name => name.trim()))) {
    // The rules of a process name are the engine's: only the backend can tell.
    const problem = await backend.fetchProcessNameProblem(name);
    if (problem) {
      throw new Refusal(`"${name}" cannot name a process: ${problem}`);
    }
  }
}

/**
 * Takes the program, the named edits and the edits that they resolve into;
 * returns the edits with a position for each process that a named edit adds
 * without one, each placed after the ones before it.
 */
function placeAddedProcesses(program: Program, named: NamedEdit[], edits: EditOp[]): EditOp[] {
  let current = program;
  return edits.map((edit, index) => {
    const source = named[index];
    const placed = edit.op === "addProcess" && source.op === "addProcess" && !source.position
      ? { ...edit, process: { ...edit.process, position: findNextFreePosition(current) } }
      : edit;
    current = applyEdit(current, placed);
    return placed;
  });
}

// Takes the groups that edits touch (id to the name of their program); returns
// the names of their programs, quoted and joined by commas.
function formatGroupList(groups: Map<string, string>): string {
  return [...new Set(groups.values())].map(name => `"${name}"`).join(", ");
}

// Takes the problems that validateEdits found; returns when there are none.
// Throws a Refusal that lists them otherwise.
function refuseProblems(problems: string[]): void {
  if (problems.length > 0) {
    throw new Refusal(["Nothing was changed. The edits break these rules:", ...problems.map(p => `- ${p}`)].join("\n"));
  }
}

// Takes the groups of processes added with another program that the edits
// touch, and whether the call says detach_groups; returns when there are none
// or the call says so. Throws a Refusal that names them otherwise, where the
// editor would ask the user.
function refuseTouchedGroups(groups: TouchedGroups, detachGroups: boolean): void {
  if (groups.size > 0 && !detachGroups) {
    throw new Refusal(
      `Nothing was changed. The edits change processes added with program ${formatGroupList(groups)} ` +
      `("Add program"), which is generated as one debasher::add_debasher_program call. Changing them dissolves ` +
      "the whole group: each of its processes is then generated on its own. Call again with " +
      "detach_groups to do so."
    );
  }
}

// Takes the backend, a program and its home directory; returns once the
// program is saved there under the digest it was loaded with. Throws a
// Refusal when the save is refused for its digest.
async function saveUnderDigest(backend: Backend, program: Program, homeDir: string): Promise<void> {
  try {
    await backend.saveProgram(program, homeDir);
  } catch (err) {
    if (err instanceof DigestConflict) {
      throw new Refusal(
        `Nothing was saved: ${err.message} Read the program again with get_program and make the edits again.`
      );
    }
    throw err;
  }
}

/**
 * Takes the backend, a home directory, named edits and the flags of the call;
 * returns the answer: with `dryRun`, the proposal of the edits, with nothing
 * saved; otherwise the changes, once saved under the digest that the program
 * was loaded with. Throws a Refusal when the edits are refused, and then
 * nothing is saved.
 */
export async function editProgram(
  backend: Backend,
  homeDir: string,
  named: NamedEdit[],
  { dryRun = false, detachGroups = false }: EditCall
): Promise<Answer> {

  const program = await loadProgram(backend, homeDir);

  const enriched = await addLibraryInfo(backend, program, named);
  await checkNamesWithEngine(backend, enriched);

  const resolution = resolveNamedEdits(program, enriched, () => crypto.randomUUID());
  if ("error" in resolution) {
    throw new Refusal(resolution.error);
  }

  refuseProblems(validateEdits(program, resolution.edits));

  // Placing the added processes is no rule, so it comes after the check
  const edits = placeAddedProcesses(program, enriched, resolution.edits);

  // The groups are looked at once the edits are known to be valid, so that no
  // call proposes to dissolve a group for edits that are refused anyway
  const groups = findGroupsTouchedBy(program, edits);
  refuseTouchedGroups(groups, detachGroups);

  // The groups are dissolved before the edits apply, and the changes are
  // described against the program before that, so that their end shows
  const edited = applyEdits(dissolveGroups(program, new Set(groups.keys())), edits);
  const changes = describeChanges(program, edited);
  const dissolved = groups.size > 0 ? `\nDissolves the groups of program ${formatGroupList(groups)}.` : "";

  if (dryRun) {
    return {
      text: `Proposal, nothing saved. Changes:\n${changes}${dissolved}`,
      structured: { edits, dissolvedGroups: [...groups.keys()] },
    };
  }

  await saveUnderDigest(backend, edited, homeDir);

  return { text: `Saved. Changes:\n${changes}${dissolved}` };

}
