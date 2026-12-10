import type { InspectNodeCommand, NodeNotice } from "../models/nodeState";
import type { Program } from "../models/program";
import type { ResidentFifoRead, TalkMode } from "../models/residentTalk";
import { apiFetch } from "./apiFetch";
import { postJson, readConflictDetail, readErrorDetail, throwIfFailed } from "./backendRequests";
import { throwIfDigestConflict } from "./digestConflict";

// Takes nothing; returns the schedulers that a program can be run with.
export async function listSchedulers(): Promise<string[]> {
  const response = await apiFetch("/api/execution/schedulers");
  await throwIfFailed(response, `Failed to list schedulers (${response.status})`);
  const { schedulers } = await response.json();
  return schedulers;
}

export interface RunProgramResult {
  started: boolean;
  // The exit code of debasher_exec and what it printed, when the backend
  // waited for it: a resident program, one run by Slurm, or a validation
  // that failed. Null otherwise.
  exitCode: number | null;
  output: string | null;
  // The digest of the artifact that the launch saved, null when
  // it did not get as far as saving.
  digest: string | null;
}

// What "Validate program" and "Check program options" answer: what
// debasher_exec printed, and the digest of the artifact saved
// before it ran.
export interface SavedOutput {
  output: string;
  digest: string;
}

// /run refused to resume the program state of a resident program, since the
// program or its program options differ from its last launch, or a launch
// since the launch record did not end well or came from outside the web UI,
// or there is no launch record: the user has to
// choose between resuming with the changed program and starting afresh.
export class LaunchRecordConflict extends Error {
  readonly hasLaunchRecord: boolean;

  constructor(hasLaunchRecord: boolean) {
    super("The program state in the output directory may come from another program.");
    this.hasLaunchRecord = hasLaunchRecord;
  }
}

// The code of the conflict in the detail of the backend's answer (see
// api/routers/execution.py).
const LAUNCH_RECORD_CONFLICT_CODE = "launch-record";

// Takes a program; launches a run of it and returns the answer: for a general
// program with the built-in scheduler as soon as it has started, otherwise once
// debasher_exec has ended. Throws a LaunchRecordConflict when a resident
// program would resume the program state of another one, unless
// `resumeChangedProgram`, and a DigestConflict when someone else saved the
// program since it was loaded.
export async function runProgram(
  program: Program,
  resumeChangedProgram = false
): Promise<RunProgramResult> {
  const query = resumeChangedProgram ? "?resumeChangedProgram=true" : "";
  const response = await postJson(`/api/execution/run${query}`, program);

  const conflict = await readConflictDetail(response, LAUNCH_RECORD_CONFLICT_CODE);
  if (conflict !== null) {
    throw new LaunchRecordConflict(Boolean(conflict.hasLaunchRecord));
  }

  await throwIfDigestConflict(response);
  await throwIfFailed(response, `Failed to run program (${response.status})`);
  const { started, exitCode, output, digest } = await response.json();
  return { started, exitCode: exitCode ?? null, output: output ?? null, digest: digest ?? null };
}

export interface LaunchCheckResult {
  // Whether the program declares a durability mode other than the one of
  // the launch that left the state, which the engine refuses to resume.
  durabilityChanged: boolean;
  hasProgramState: boolean;
  hasLaunchRecord: boolean;
  // There is program state, and the program may differ from the one that
  // produced it (see "The directories of a resident program" in
  // doc/design_doc_webui.md): "Run program" asks before launching.
  needsConfirmation: boolean;
}

// Takes a resident program; returns whether "Run program" has to ask before it
// launches.
export async function checkLaunch(program: Program): Promise<LaunchCheckResult> {
  const response = await postJson("/api/execution/launch-check", program);
  await throwIfFailed(response, `Failed to check the launch (${response.status})`);
  return response.json();
}

// What "Run tests" reports, from the exit status of debasher_test (see
// "Running the tests" in doc/design_doc_webui.md).
export type TestOutcome = "passed" | "failed" | "noTests" | "notRun" | "timedOut";

// What each test outcome tells the user, in the editor and to an agent.
export const TEST_OUTCOME_MESSAGES: Record<TestOutcome, string> = {
  passed: "Every test passed.",
  failed: "Some tests failed.",
  noTests: 'The program has no tests: "Add test", in the context menu of a process, writes a first one.',
  notRun: "The tests could not be run.",
  timedOut: "The tests did not end in time, and were stopped.",
};

// What "Run tests" answers: the test outcome, the reports of bats and pytest,
// and the digest of the artifact saved before the tests ran.
export interface TestRun {
  outcome: TestOutcome;
  output: string;
  digest: string;
}

// Takes a program; saves it, runs its business tests and returns their outcome.
// Throws a DigestConflict as runProgram does, and while there is a run in
// progress.
export async function runTests(program: Program): Promise<TestRun> {
  const response = await postJson("/api/execution/run-tests", program);
  await throwIfDigestConflict(response);
  await throwIfFailed(response, `Failed to run the tests (${response.status})`);
  const { outcome, output, digest } = await response.json();
  return { outcome, output, digest };
}

// Takes the path of a request that saves the program before debasher_exec
// runs, the program and what failed, for the message of an error; returns what
// the request answers. Throws a DigestConflict when someone else saved the
// program since it was loaded.
async function postForSavedOutput(path: string, program: Program, failure: string): Promise<SavedOutput> {
  const response = await postJson(path, program);
  await throwIfDigestConflict(response);
  await throwIfFailed(response, `${failure} (${response.status})`);
  const { output, digest } = await response.json();
  return { output, digest };
}

// Takes a program; saves it and returns what debasher_exec --validate printed.
// Throws what postForSavedOutput throws.
export async function validateProgram(program: Program): Promise<SavedOutput> {
  return postForSavedOutput("/api/execution/validate", program, "Failed to validate the program");
}

export type ProgramState = "finished" | "in-progress" | "unfinished";

export interface ProgramStatusResult {
  output: string;
  state: ProgramState;
}

// Takes a program; returns the state of the run in its output directory and
// what debasher_status printed.
export async function fetchProgramStatus(program: Program): Promise<ProgramStatusResult> {
  const response = await postJson("/api/execution/status", program);
  await throwIfFailed(response, `Failed to get program status (${response.status})`);
  return response.json();
}

// Takes a program; returns what debasher_status prints of its output directory.
export async function getProgramStatus(program: Program): Promise<string> {
  const { output } = await fetchProgramStatus(program);
  return output;
}

// Takes a program; returns the state of the run in its output directory.
export async function getProgramState(program: Program): Promise<ProgramState> {
  const { state } = await fetchProgramStatus(program);
  return state;
}

export interface ProcessStatusesResult {
  // Per-process statuses as reported by debasher_status (e.g. "FINISHED",
  // "IN-PROGRESS", "UNFINISHED", "UNFINISHED_BUT_RUNNABLE", "TO-DO"),
  // keyed by process name; for a resident program, UNFINISHED_BUT_RUNNABLE
  // is given as UNFINISHED.
  statuses: Record<string, string>;
  // Whether debasher_status reports the run in progress: some process is
  // in progress, or debasher_exec is preparing the run or launching its
  // processes, while every process may still show the statuses of the run
  // before.
  runInProgress: boolean;
  // Only for a resident program: whether its output directory holds
  // program state, which the next launch resumes. False otherwise.
  hasProgramState: boolean;
  // What debasher_status printed, shown when a run did not finish.
  output: string;
  // Only for a resident program: the notices of its nodes.
  notices: NodeNotice[];
}

// Takes a program; returns a reading of its output directory, from which the
// canvas colors the nodes and the run phase is derived.
export async function getProcessStatuses(program: Program): Promise<ProcessStatusesResult> {
  const response = await postJson("/api/execution/process-statuses", program);
  await throwIfFailed(response, `Failed to get process statuses (${response.status})`);
  const { statuses, runInProgress, hasProgramState, output, notices } = await response.json();
  return {
    statuses,
    runInProgress: runInProgress ?? false,
    hasProgramState: hasProgramState ?? false,
    output: output ?? "",
    notices: notices ?? [],
  };
}

// Takes the path of a request, its body and the message of an error without a
// reason; returns the output that the request answers.
async function postForOutput(
  path: string,
  body: Record<string, unknown>,
  fallback: string
): Promise<string> {
  const response = await postJson(path, body);
  await throwIfFailed(response, fallback);
  const { output } = await response.json();
  return output;
}

// Takes a program, a process name and, for a process that ran as several tasks,
// a task index; returns what the process wrote into its standard output.
export async function getProcessStdout(
  program: Program,
  processName: string,
  taskIndex?: number
): Promise<string> {
  return postForOutput(
    "/api/execution/process-stdout",
    { program, processName, taskIndex },
    `Failed to get stdout for ${processName}.`
  );
}

// Takes a program, a process name and, for a process that ran as several tasks,
// a task index; returns the log of the task.
export async function getProcessSchedOut(
  program: Program,
  processName: string,
  taskIndex?: number
): Promise<string> {
  return postForOutput(
    "/api/execution/process-sched-out",
    { program, processName, taskIndex },
    `Failed to get scheduler output for ${processName}.`
  );
}

// Takes a program, a process name and, for a process that ran as several tasks,
// a task index; returns the options that the process was given, one per line.
export async function getProcessOpts(
  program: Program,
  processName: string,
  taskIndex?: number
): Promise<string> {
  return postForOutput(
    "/api/execution/process-opts",
    { program, processName, taskIndex },
    `Failed to get options for ${processName}.`
  );
}

// A FIFO of a run, by the process, the label of its option and, for a process
// that ran as several tasks, the task: the backend takes its path from what the
// task gave the option, since the value of the option may be an expression that
// only the task expands.
export interface FifoRef {
  processName: string;
  optionLabel: string;
  taskIndex?: number;
}

// Takes a FIFO; returns how it is named in a message.
function describeFifo(fifo: FifoRef): string {
  const task = fifo.taskIndex === undefined ? "" : ` (task ${fifo.taskIndex})`;
  return `${fifo.processName}${task} ${fifo.optionLabel}`;
}

// Takes a program and one of its mirrored FIFOs; returns the mirror log.
export async function getFifoMirror(program: Program, fifo: FifoRef): Promise<string> {
  return postForOutput(
    "/api/execution/fifo-mirror",
    { program, ...fifo },
    `Failed to get mirrored fifo output for ${describeFifo(fifo)}.`
  );
}

// Takes a program, an unconnected input FIFO and a text; writes the text into
// the FIFO as one line and returns whether it did. A failure comes back as
// `error`, to be shown inline, and not as an exception.
export async function writeFifo(
  program: Program,
  fifo: FifoRef,
  text: string
): Promise<{ ok: boolean; error?: string }> {
  const response = await postJson("/api/execution/fifo-write", { program, ...fifo, text });

  if (!response.ok) {
    return { ok: false, error: await readErrorDetail(response, `Failed to write to ${describeFifo(fifo)}.`) };
  }

  return response.json();
}

// Takes a program, an unconnected output FIFO and a signal to abort the
// request; returns the next line, `timedOut` when none came within the bound
// of the backend, which is no error, or the error.
export async function readFifo(
  program: Program,
  fifo: FifoRef,
  signal?: AbortSignal
): Promise<{ line?: string; timedOut?: boolean; error?: string }> {
  const response = await postJson("/api/execution/fifo-read", { program, ...fifo }, signal);

  if (!response.ok) {
    return { error: await readErrorDetail(response, `Failed to read from ${describeFifo(fifo)}.`) };
  }

  return response.json();
}

// Takes a resident program, an external input, a payload and how it is written
// (any JSON value, or a text sent as a string); writes it as a DATA envelope on
// one line, whole or not at all, and returns whether it did, or the error.
export async function writeResidentFifo(
  program: Program,
  fifo: FifoRef,
  text: string,
  mode: TalkMode
): Promise<{ ok: boolean; error?: string }> {
  const response = await postJson("/api/execution/resident-fifo-write", { program, ...fifo, text, mode });

  if (!response.ok) {
    return { ok: false, error: await readErrorDetail(response, `Failed to write to ${describeFifo(fifo)}.`) };
  }

  return response.json();
}

// Takes a resident program and a business output with no reader; takes the
// next envelope from the FIFO, skipping blank lines and HELLO, and returns it,
// `timedOut` when none came within the bound of the backend, or the error.
export async function readResidentFifo(program: Program, fifo: FifoRef): Promise<ResidentFifoRead> {
  const response = await postJson("/api/execution/resident-fifo-read", { program, ...fifo });

  if (!response.ok) {
    return { error: await readErrorDetail(response, `Failed to read from ${describeFifo(fifo)}.`) };
  }

  return response.json();
}

// Takes a program, a process name and, for a process that ran as several tasks,
// a task index; returns the value that the process was given for each option,
// by label, none when it has not run.
export async function getProcessResolvedOptions(
  program: Program,
  processName: string,
  taskIndex?: number
): Promise<Record<string, string>> {
  const response = await postJson("/api/execution/process-resolved-options", { program, processName, taskIndex });
  await throwIfFailed(response, `Failed to get resolved options for ${processName}.`);
  const { values } = await response.json();
  return values;
}

// Takes a resident program, a process name, a task index for a process of
// several nodes, and what to read of the node; returns what
// debasher_inspect_resident printed, parsed, or the error that it reported.
export async function inspectNode<T>(
  program: Program,
  processName: string,
  taskIndex: number | undefined,
  command: InspectNodeCommand
): Promise<{ result: T | null; error: string | null }> {
  const response = await postJson("/api/execution/inspect-node", { program, processName, taskIndex, ...command });
  await throwIfFailed(response, `Failed to inspect node ${processName}.`);
  return response.json();
}

// Takes a program and the run directory of a batch run that is a whole general
// program; returns what debasher_status prints of that directory.
export async function getBatchRunStatus(program: Program, runDir: string): Promise<string> {
  return postForOutput(
    "/api/execution/batch-run-status",
    { program, runDir },
    `Failed to get the status of ${runDir}.`
  );
}

export type PathInspection =
  | { kind: "file"; content: string }
  | { kind: "binary" }
  | { kind: "directory"; entries: string[] }
  | { kind: "missing" }
  | { kind: "unreadable"; content: string };

// Takes a path; returns the content of the file, or the entries of the
// directory, that is there.
export async function inspectPath(path: string): Promise<PathInspection> {
  const response = await postJson("/api/execution/inspect-path", { path });
  await throwIfFailed(response, `Failed to inspect ${path}.`);
  return response.json();
}

// Takes a path and what inspectPath returned for it; returns the text to show:
// the content, the entries, or why neither is shown, the error of a path that
// the server could not read included.
export function formatPathInspection(path: string, result: PathInspection): string {
  return result.kind === "file"
    ? result.content
    : result.kind === "directory"
      ? (result.entries.length > 0 ? result.entries.join("\n") : "(empty directory)")
      : result.kind === "binary"
        ? `Warning: ${path} looks like a binary file. Content not shown.`
        : result.kind === "unreadable"
          ? result.content
          : `Nothing to show at ${path}: it does not exist, or is not a regular file or a directory.`;
}

// Takes a program and a process name; returns the indices of the tasks that
// left some file, none for a process that ran as a single task. They may be
// thousands, and not contiguous.
export async function getProcessTasks(
  program: Program,
  processName: string
): Promise<number[]> {
  const response = await postJson("/api/execution/process-tasks", { program, processName });
  await throwIfFailed(response, `Failed to list tasks for ${processName}.`);
  const { taskIndices } = await response.json();
  return taskIndices;
}

// Takes a program; saves it and returns what debasher_exec --check-proc-opts
// printed. Throws what postForSavedOutput throws.
export async function checkProgramOptions(program: Program): Promise<SavedOutput> {
  return postForSavedOutput("/api/execution/check-program-options", program, "Failed to check program options");
}

// Takes a program; empties its output directory and returns whether it did: not
// when the backend found nothing to reset, or a directory that must not be.
export async function resetOutputDir(program: Program): Promise<boolean> {
  const response = await postJson("/api/execution/reset-output-dir", program);
  await throwIfFailed(response, `Failed to reset output directory (${response.status})`);
  const { cleared } = await response.json();
  return cleared;
}

export interface ResetProgramStateResult {
  output: string;
  exitCode: number;
}

// Takes a resident program and whether to delete its program state instead of
// setting it aside; returns what debasher_reset_resident printed and its exit
// code.
export async function resetProgramState(
  program: Program,
  deleteState: boolean
): Promise<ResetProgramStateResult> {
  const response = await postJson("/api/execution/reset-program-state", { program, delete: deleteState });
  await throwIfFailed(response, `Failed to reset the program state (${response.status})`);
  return response.json();
}

export interface StopResult {
  output: string;
  exitCode: number | null;
}

// Takes the path of a request that stops a program or a process, its body and
// what failed, for the message of an error; returns what the tool printed and
// its exit code.
async function postStop(endpoint: string, body: unknown, fallback: string): Promise<StopResult> {
  const response = await postJson(endpoint, body);
  await throwIfFailed(response, `${fallback} (${response.status})`);
  const { output, exitCode } = await response.json();
  return { output, exitCode: exitCode ?? null };
}

// Takes a program; stops it, a resident one in order, and returns once it has
// stopped, with what the tool printed and its exit code: 0 for a stop, 2 for a
// stop of debasher_stop_resident that fell back to the hard kill, 1 for an
// error.
export async function stopProgram(program: Program): Promise<StopResult> {
  return postStop("/api/execution/stop", program, "Failed to stop program");
}

// Takes a resident program; kills it at once and returns what debasher_stop
// printed and its exit code.
export async function killProgram(program: Program): Promise<StopResult> {
  return postStop("/api/execution/kill", program, "Failed to kill program");
}

export interface RelaunchResult {
  output: string;
  exitCode: number;
  // The tasks that the web UI relaunched, as <process> or <process>:<idx>.
  relaunched: string[];
}

// Takes the path of a request that restarts or relaunches a node, the program,
// the process name and what failed, for the message of an error; returns what
// the tools printed, the exit code and the tasks relaunched.
async function postNodeAction(
  endpoint: string,
  program: Program,
  processName: string,
  fallback: string
): Promise<RelaunchResult> {
  const response = await postJson(endpoint, { program, processName });
  await throwIfFailed(response, `${fallback} (${response.status})`);
  const { output, exitCode, relaunched } = await response.json();
  return { output, exitCode, relaunched: relaunched ?? [] };
}

// Takes a resident program and a process name; kills the tasks of the process,
// which the Supervisor relaunches, or the backend without one. Returns what
// postNodeAction returns.
export async function restartNode(program: Program, processName: string): Promise<RelaunchResult> {
  return postNodeAction("/api/execution/restart-node", program, processName, "Failed to restart node");
}

// Takes a resident program without a Supervisor and a process name; relaunches
// the tasks of the process that are down. Returns what postNodeAction returns.
export async function relaunchNode(program: Program, processName: string): Promise<RelaunchResult> {
  return postNodeAction("/api/execution/relaunch-node", program, processName, "Failed to relaunch node");
}

export interface SnapshotResult {
  output: string;
  // 0 a round that closed at every node, 2 one that did not close at some
  // node, 1 an error of usage or setup.
  exitCode: number;
  epoch: number | null;
  // With exit code 2, the nodes at which the round did not close.
  pendingNodes: string[];
}

// Takes a live resident program; starts a round and returns, once it has closed
// at every node or timed out, how it ended.
export async function takeSnapshot(program: Program): Promise<SnapshotResult> {
  const response = await postJson("/api/execution/snapshot", program);
  await throwIfFailed(response, `Failed to take a snapshot (${response.status})`);
  const { output, exitCode, epoch, pendingNodes } = await response.json();
  return { output, exitCode, epoch: epoch ?? null, pendingNodes: pendingNodes ?? [] };
}

// Takes a resident program; returns whether its Supervisor was launched with
// -no-hold-fifos, as the options it was given say.
export async function wasLaunchedWithNoHoldFifos(program: Program): Promise<boolean> {
  const response = await postJson("/api/execution/launched-with-no-hold-fifos", program);
  await throwIfFailed(response, `Failed to read the launch options (${response.status})`);
  const { launchedWithNoHoldFifos } = await response.json();
  return launchedWithNoHoldFifos;
}

// Takes a program and a process name; stops every task of the process and
// returns what debasher_stop printed and its exit code.
export async function stopProcess(program: Program, processName: string): Promise<StopResult> {
  return postStop("/api/execution/stop-process", { program, processName }, `Failed to stop process ${processName}`);
}
