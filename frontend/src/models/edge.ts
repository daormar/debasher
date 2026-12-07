import type { ProgramOption } from "./option";
import type { ProgramProcess } from "./process";
import type { Program } from "./program";

// How the canvas draws an edge: as a line between its two handles, or as a
// label edge, a short stub at each handle that names the other end, with no
// line between them. It only changes the drawing: script generation ignores
// it.
export type EdgeDisplay = "line" | "label";

export interface ProgramEdge {

  id: string;

  sourceProcessId: string;

  sourceOptionId: string;

  targetProcessId: string;

  targetOptionId: string;

  // Absent in a program saved before edges had a display: a line.
  display?: EdgeDisplay;

}

export function isLabelEdge(edge: ProgramEdge): boolean {
  return edge.display === "label";
}

// Takes an edge; returns the key of the output it leaves, the ids of its
// process and of the option.
export function getEdgeSourceKey(edge: ProgramEdge): string {
  return `${edge.sourceProcessId}:${edge.sourceOptionId}`;
}

// Takes an edge; returns the key of the input it reaches, the ids of its
// process and of the option.
export function getEdgeTargetKey(edge: ProgramEdge): string {
  return `${edge.targetProcessId}:${edge.targetOptionId}`;
}

export interface EdgeEnds {
  sourceProcess: ProgramProcess | undefined;
  sourceOption: ProgramOption | undefined;
  targetProcess: ProgramProcess | undefined;
  targetOption: ProgramOption | undefined;
}

// Takes a program and an edge, which may not be one of its edges yet; returns
// the process and the option at each end, undefined for one that the program
// does not have.
export function findEdgeEnds(program: Program, edge: ProgramEdge): EdgeEnds {
  const sourceProcess = program.processes.find(process => process.id === edge.sourceProcessId);
  const targetProcess = program.processes.find(process => process.id === edge.targetProcessId);
  return {
    sourceProcess,
    sourceOption: sourceProcess?.options.find(option => option.id === edge.sourceOptionId),
    targetProcess,
    targetOption: targetProcess?.options.find(option => option.id === edge.targetOptionId),
  };
}

// What names one end of an edge to the user, in the stub of a label edge and
// wherever an input is connected by name: "<process> <option>".
export function edgeEndText(processName: string, optionLabel: string): string {
  return `${processName} ${optionLabel}`;
}

// The "[proc;opt]" sentinel a connected option's value takes, shared by
// the edits that derive it (see programEdits.ts) and any UI that needs to
// display the same thing read-only.
export function buildConnectionSentinel(
  sourceProcessName: string,
  sourceOptionLabel: string
): string {
  return `[${sourceProcessName};${sourceOptionLabel}]`;
}
