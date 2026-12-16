// The actions on a process itself in its context menu, after the inspection
// actions (see "Inspecting a process" and "Restarting and relaunching a node"
// in doc/design_doc_webui.md).

import { offersRelaunchNode, offersRestartNode } from "./residentRun";
import type { ProgramProcess } from "./process";
import type { Program } from "./program";
import type { ResidentRunPhase } from "./residentRun";

// An action on the process itself: "Relaunch node" (see offersRelaunchNode),
// and, in a destructive color, "Stop process" in a general program or
// "Restart node" on a node of a resident program (see offersRestartNode).
export interface NodeAction {
  label: "Stop process" | "Restart node" | "Relaunch node";
  action: "stop" | "restart" | "relaunch";
  disabled: boolean;
  destructive: boolean;
}

// Takes the program of the run, a process of the canvas, the run phase of a
// resident program and whether a run is in progress in the output directory;
// returns the actions on the process itself that its context menu offers,
// none on a process that the run does not have, such as one added since.
export function getNodeActions(
  program: Pick<Program, "programType" | "processes">,
  process: ProgramProcess,
  residentPhase: ResidentRunPhase,
  isRunInProgress: boolean
): NodeAction[] {

  if (!program.processes.some(candidate => candidate.id === process.id)) {
    return [];
  }

  // Without a run there is nothing to stop
  if (program.programType !== "resident") {
    return [{ label: "Stop process", action: "stop", disabled: !isRunInProgress, destructive: true }];
  }

  // The actions on a node act on a live program only
  const notLive = residentPhase !== "live";
  const actions: NodeAction[] = [];

  if (offersRelaunchNode(program)) {
    actions.push({ label: "Relaunch node", action: "relaunch", disabled: notLive, destructive: false });
  }

  if (offersRestartNode(program, process)) {
    actions.push({ label: "Restart node", action: "restart", disabled: notLive, destructive: true });
  }

  return actions;

}
