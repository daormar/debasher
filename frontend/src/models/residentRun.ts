// Running a resident program (see the sections from "Launching a resident
// program" to "Snapshots of a resident program" in doc/design_doc_webui.md):
// its run phase, what the exit codes of the tools that stop it or take a
// snapshot of it mean, "Restart node" and "Relaunch node".

import type { ProgramEdge } from "./edge";
import type { RunRequest } from "./generalRun";
import { hasSupervisor } from "./node";
import type { ProgramProcess } from "./process";
import type { Program } from "./program";

// The run phase of a resident program. Unlike the run phase of a general
// program, it does not follow a run of this tab: it is derived from the
// process statuses and the run in progress, read whoever launched the program,
// from whether the output directory holds program state, and from a request
// of this tab not answered yet.
export type ResidentRunPhase = "new" | "live" | "stopped" | RunRequest;

// Takes the process statuses, whether the output directory holds program
// state, whether a run is in progress there and the request of this tab not
// answered yet; returns the run phase.
export function getResidentRunPhase(
  statuses: Record<string, string>,
  hasProgramState: boolean,
  runInProgress: boolean,
  request: RunRequest | null
): ResidentRunPhase {

  if (request !== null) {
    return request;
  }

  if (Object.values(statuses).includes("IN-PROGRESS")) {
    return "live";
  }

  // With no process in progress, the run in progress is a debasher_exec
  // that holds the lock of the output directory and prepares the program,
  // launched by this tab or by anyone else
  if (runInProgress) {
    return "launching";
  }

  return hasProgramState ? "stopped" : "new";

}

// Takes the process statuses of a stopped program; returns true when it
// stopped in order, every process of it having finished, rather than
// abruptly: after a hard kill, a Supervisor that gave up on a node, or a node
// that failed in a program without a Supervisor.
export function hasStoppedInOrder(statuses: Record<string, string>): boolean {
  const values = Object.values(statuses);
  return values.length > 0 && values.every(status => status === "FINISHED");
}

// Returns true when `program` runs in the durable mode (see "The non-durable
// mode" in doc/design_doc_resident.md): what a stop and a crash leave
// differs, and so do the texts below.
export function isDurable(program: Pick<Program, "durability">): boolean {
  return program.durability !== "non-durable";
}

// What a fresh start means in a non-durable program, where no node keeps a
// checkpoint or an input log.
const STARTS_AFRESH =
  "The program is non-durable: the next launch starts every node with its " +
  "initial state, over the files its process left.";

// Takes whether the program is durable; returns what a program stopped in
// order says of how it stopped, both in the indicator of the run and in
// get_status of the MCP server.
export function describeStopInOrder(durable: boolean): string {
  return durable
    ? "Program stopped in order. The next launch resumes it with nothing lost."
    : `Program stopped: every node ended. ${STARTS_AFRESH}`;
}

// Takes whether the program is durable; returns what a program stopped
// abruptly says of how it stopped, where describeStopInOrder says it.
export function describeAbruptStop(durable: boolean): string {
  return durable
    ? "Program stopped abruptly: some node did not end cleanly, after a hard " +
      "kill, a node that failed, or a Supervisor that gave up on a node. The " +
      "next launch resumes each node from its last checkpoint and its input " +
      "log, and what the FIFOs held may have been lost."
    : "Program stopped abruptly: some node did not end cleanly, after a hard " +
      "kill, a node that failed, or a Supervisor that gave up on a node. " +
      STARTS_AFRESH;
}

// Takes whether the program is durable; returns what a hard kill leaves,
// said both when the user is asked to confirm "Kill program" and when
// debasher_stop_resident falls back to it.
export function describeHardKillConsequences(durable: boolean): string {
  return durable
    ? "Each node resumes from its last checkpoint and its input log, and what " +
      "the FIFOs held may be lost, at most what a pipe holds for each business " +
      "channel, which the nodes that read them report as a gap in the sequence " +
      "numbers when they resume."
    : "What the nodes held in memory and what the FIFOs held is lost, and " +
      "nothing reports it. " + STARTS_AFRESH;
}

// Takes the exit code of debasher_stop_resident and whether the program is
// durable; returns what it means, for "Stop program".
export function describeStopOutcome(exitCode: number | null, durable = true): string {

  if (exitCode === 0) {
    return durable
      ? "Stopped in order. Every node halted in the same round, and the " +
        "next launch resumes the program with nothing lost."
      : `Stopped. Every node ended, with no halt, since a non-durable program has no rounds. ${STARTS_AFRESH}`;
  }

  if (exitCode === 2) {
    return (durable
      ? "The ordered shutdown did not end (a node ended before it halted, or " +
        "the timeout passed), and fell back to the hard kill of debasher_stop. "
      : "The stop did not end within the timeout, and fell back to the hard " +
        "kill of debasher_stop. ") +
      "The program has ended, but was killed. Read the error above and the " +
      "scheduler output of the node it names before launching again. " +
      describeHardKillConsequences(durable);
  }

  if (exitCode === 1) {
    return "The program could not be stopped: an error of usage or setup.";
  }

  return `debasher_stop_resident ended with exit code ${exitCode}.`;

}

// Takes a program and a process of it; returns true when "Restart node" is
// offered on the process: on every node of a resident program but the
// Supervisor, which nothing supervises. The action kills the node, and the
// Supervisor relaunches it, or the backend in a program without a Supervisor.
export function offersRestartNode(
  program: Pick<Program, "programType">,
  process: ProgramProcess
): boolean {
  return program.programType === "resident" && process.nodeKind !== "Supervisor";
}

// Takes a program; returns true when "Relaunch node", which relaunches the
// tasks of a node that are down, is offered on its nodes: only in a resident
// program without a Supervisor, whose own relaunches it would compete with.
export function offersRelaunchNode(
  program: Pick<Program, "programType" | "processes">
): boolean {
  return program.programType === "resident" && !hasSupervisor(program.processes);
}

// Takes the tasks that the backend relaunched, the exit code and whether the
// program is durable; returns what it says of them, for "Relaunch node", and
// for "Restart node" in a program without a Supervisor.
export function describeRelaunchOutcome(relaunched: string[], exitCode: number | null, durable: boolean): string {

  if (exitCode !== 0) {
    const done = relaunched.length > 0
      ? `after relaunching ${relaunched.join(", ")}`
      : "and relaunched nothing";
    return `It ended with exit code ${exitCode}, ${done}. What the tools printed:`;
  }

  if (relaunched.length === 0) {
    return "No task of the node was down: nothing was relaunched.";
  }

  // A node of a non-durable program keeps no checkpoint and no input log
  return `Relaunched ${relaunched.join(", ")}, ` +
    (durable ? "from its last checkpoint and its input log." : "with its initial state.");

}

// Takes the edges of a program and the id of a process; returns true when
// the node has a channel whose two ends are restarted together: a self-loop,
// or a channel between two tasks of the process. Only such a channel relies
// on the Supervisor to hold it while the node is down.
export function restartsWithBothEnds(edges: ProgramEdge[], processId: string): boolean {
  return edges.some(edge => edge.sourceProcessId === processId && edge.targetProcessId === processId);
}

// Takes a node, whether the program has a Supervisor, whether a channel of
// the node may lose what it holds and whether the program is durable;
// returns the paragraphs of the warning
// with which "Restart node" asks for confirmation. With a Supervisor,
// `losesHeldChannel` means that the node has a channel whose two ends restart
// together and that the program was launched with -no-hold-fifos; without
// one, only the former, since nothing holds such a channel.
export function buildRestartNodeWarning(
  process: ProgramProcess,
  supervised: boolean,
  losesHeldChannel: boolean,
  durable: boolean
): string[] {

  const relauncher = supervised
    ? "the Supervisor relaunches it"
    : "the web UI relaunches it once every task of it is down";

  const warning = [
    `The node is killed, as in a crash, and ${relauncher}: ` +
    (durable
      ? "it restarts from its last checkpoint and replays its input log"
      : "it restarts with its initial state, so its node state is lost") +
    "; what its FIFOs hold is kept by the nodes at their other ends.",
  ];

  const mode = process.optionsHandler.mode;
  if (mode === "array" || mode === "generator") {
    warning.push("Every task of the node restarts, since debasher_stop stops a process as a whole.");
  }

  if (losesHeldChannel) {
    warning.push(supervised
      ? "The program was launched with -no-hold-fifos, and the node has a " +
        "channel whose two ends restart together (a self-loop, or a channel " +
        "between two of its tasks): what that channel holds may be lost."
      : "The node has a channel whose two ends restart together (a " +
        "self-loop, or a channel between two of its tasks), and there is no " +
        "Supervisor to hold it: what that channel holds may be lost."
    );
  }

  if (supervised) {
    warning.push(
      "A node restarted again and again before it sends a heartbeat counts for " +
      "the Supervisor as a node that crashes after every relaunch: after a few " +
      "times the Supervisor gives up on it and stops the program."
    );
  }

  return warning;

}

// Takes the exit code of debasher_snapshot_resident, the epoch of its round
// and the nodes that did not close it; returns what the outcome of "Take
// snapshot" means.
export function describeSnapshotOutcome(
  exitCode: number,
  epoch: number | null,
  pendingNodes: string[]
): string {

  const round = epoch === null ? "The round" : `Round ${epoch}`;

  if (exitCode === 0) {
    return `${round} closed at every node: each one wrote a checkpoint of it ` +
      "and pruned its input log.";
  }

  if (exitCode === 2) {
    const where = pendingNodes.length > 0 ? ` at ${pendingNodes.join(", ")}` : " at some node";
    return `${round} did not close${where}. What the tool printed says why.`;
  }

  if (exitCode === 1) {
    return "No round was started: an error of usage or setup.";
  }

  return `debasher_snapshot_resident ended with exit code ${exitCode}.`;

}
