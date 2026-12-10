import { useEffect, useState, type RefObject } from "react";

import type { Program } from "../models/program";
import { isTokenRefused } from "../api/apiFetch";
import type { ProcessStatusesResult } from "../api/executionApi";
import {
  getProcessStatuses,
  getProgramState,
  killProgram as requestKill,
  resetOutputDir as requestOutputDirReset,
  resetProgramState as requestProgramStateReset,
  runProgram,
  stopProgram,
  checkProgramOptions as requestOptionsCheck,
  runTests as requestTests,
  validateProgram as requestValidation,
} from "../api/executionApi";
import type { GeneralRunTracking } from "../models/generalRun";
import {
  INITIAL_GENERAL_TRACKING,
  LAUNCHED_GENERAL_TRACKING,
  getGeneralRunPhase,
  advanceGeneralTracking,
  markTrackingStopped,
} from "../models/generalRun";
import type { ResidentRequest } from "../models/residentRun";
import { getResidentRunPhase } from "../models/residentRun";
import type { NodeNotice } from "../models/nodeState";

// What a reading gives when there is nothing to report.
const NO_PROCESS_STATUSES: ProcessStatusesResult = {
  statuses: {},
  runInProgress: false,
  hasProgramState: false,
  output: "",
  notices: [],
};

// How long after the answer of a reading of debasher_status the next one is
// asked for, in milliseconds. The readings give the process statuses, from
// which the canvas colors the nodes and the run phase is derived, and go on
// whenever an output directory is set, whoever launched the run in it.
const PROCESS_STATUS_POLL_INTERVAL_MS = 5000;

// The function through which the store sends every request that writes the
// program into its home directory. Takes the program to write and the
// request, a function that sends a program to the backend; returns what the
// request answers. Throws a DigestConflict again once the banner is open.
export type WriteProgram = <T extends { digest: string | null }>(
  programToWrite: Program,
  request: (programToWrite: Program) => Promise<T>
) => Promise<T>;

// The run of the program in its output directory, as the tab follows it. Takes
// the program, a ref to the latest program, which a poll sends, and the
// function that sends the requests that save the program; returns the process
// statuses, the run phases derived from them, and the requests that launch,
// stop, kill, validate, check, test and reset.
export function useProgramRun(program: Program, programRef: RefObject<Program>, writeProgram: WriteProgram) {

  // Takes and returns nothing; throws when there is a run in progress in the
  // output directory.
  async function ensureNoRunInProgress() {

    const state = await getProgramState(program);

    if (state === "in-progress") {
      throw new Error("A run is already in progress for this output directory.");
    }

  }

  // The request of this tab to launch the program, or to stop or kill it,
  // that has not been answered yet: the run phase shows it until the answer
  // comes. Nothing that happens to the tab stops a run: it lives in its
  // output directory, whoever launched it (see "A run that outlives the tab"
  // in doc/design_doc_webui.md).
  const [runRequest, setRunRequest] =
    useState<ResidentRequest | null>(null);

  // The phase of a run of a general program as the readings of the process
  // statuses leave it (see models/generalRun.ts).
  const [generalTracking, setGeneralTracking] =
    useState<GeneralRunTracking>(INITIAL_GENERAL_TRACKING);

  // What debasher_status printed at the last reading, shown when a run did
  // not finish.
  const [statusOutput, setStatusOutput] =
    useState("");

  // Takes a request of the tab and the action that sends it; runs the action
  // with the phase of the request shown, and returns what the action returns.
  // Throws what it throws.
  async function sendRunRequest<T>(
    request: ResidentRequest,
    action: () => Promise<T>
  ): Promise<T> {

    setRunRequest(request);

    try {
      const result = await action();
      // The phase goes on to what the request left, without waiting for the
      // next poll
      await refreshProcessStatuses();
      return result;
    } finally {
      setRunRequest(null);
    }

  }

  // Takes whether a resident program resumes the state of a program that
  // differs from it, false for a general program; launches the program and
  // returns the answer of /run. Throws when there is a run in progress, and
  // what runProgram throws.
  async function startProgramRun(resumeChangedProgram = false) {

    if (program.programType === "resident") {
      return sendRunRequest("launching", async () => {
        await ensureNoRunInProgress();
        return writeProgram(program, programToWrite => runProgram(programToWrite, resumeChangedProgram));
      });
    }

    // A general run is followed from the next poll on, not at once: the
    // first readings after a launch may still show the run before, and two
    // of them with nothing in progress end the phase "launching".
    setRunRequest("launching");

    try {
      await ensureNoRunInProgress();
      const result = await writeProgram(program, runProgram);
      // Only a run that started is followed as launched: the tracking starts
      // again at "launching", with no quiet reading counted, so that the
      // readings that may still show the run before do not end it
      if (result.started) {
        setGeneralTracking(LAUNCHED_GENERAL_TRACKING);
      }
      return result;
    } finally {
      setRunRequest(null);
    }

  }

  // "Validate program", which saves the program first. Takes nothing; returns
  // what debasher_exec printed.
  async function validateProgram() {
    const { output } = await writeProgram(program, requestValidation);
    return output;
  }

  // "Check program options", which saves the program first. Takes nothing;
  // returns what debasher_exec printed.
  async function checkProgramOptions() {
    const { output } = await writeProgram(program, requestOptionsCheck);
    return output;
  }

  // "Run tests", which saves the program first. Takes nothing; returns the test
  // outcome and the reports of the tests.
  async function runTests() {
    const { outcome, output } = await writeProgram(program, requestTests);
    return { outcome, output };
  }

  // "Stop program". Takes nothing; returns what the tool printed and its exit
  // code.
  function stopRun() {
    return sendRunRequest("stopping", async () => {
      const result = await stopProgram(program);
      if (program.programType !== "resident") {
        setGeneralTracking(markTrackingStopped);
      }
      return result;
    });
  }

  // "Kill program". Takes nothing; returns what the tool printed and its exit
  // code.
  function killResidentProgram() {
    return sendRunRequest("stopping", () => requestKill(program));
  }

  const [processStatuses, setProcessStatuses] =
    useState<Record<string, string>>({});

  // Whether debasher_status reported the run in progress at the last
  // reading, which it does from before any process is in progress, while
  // debasher_exec prepares the run.
  const [isRunInProgress, setIsRunInProgress] =
    useState(false);

  const [hasProgramState, setHasProgramState] =
    useState(false);

  const [nodeNotices, setNodeNotices] =
    useState<NodeNotice[]>([]);

  const residentPhase =
    getResidentRunPhase(processStatuses, hasProgramState, isRunInProgress, runRequest);

  const runPhase =
    getGeneralRunPhase(generalTracking, runRequest);

  const runOutput =
    runPhase === "unfinished" ? statusOutput : null;

  // Takes a reading; puts it into the state of the tab, and the run phase with
  // it. Returns nothing.
  function applyProcessStatuses(result: ProcessStatusesResult) {
    setProcessStatuses(result.statuses);
    setIsRunInProgress(result.runInProgress);
    setHasProgramState(result.hasProgramState);
    setNodeNotices(result.notices);
    setStatusOutput(result.output);
    setGeneralTracking(prev => advanceGeneralTracking(prev, result.statuses, result.runInProgress));
  }

  // Takes a program; returns a reading of its output directory, or null when
  // the request fails. Never throws.
  async function readProcessStatuses(current: Program): Promise<ProcessStatusesResult | null> {
    try {
      return await getProcessStatuses(current);
    } catch {
      // A failure says nothing of the run: a backend that restarts, or a
      // request lost, must not clear what the tab shows nor end the phase
      return null;
    }
  }

  // Takes and returns nothing; reads the process statuses at once, besides the
  // poll, after a request that changes them.
  async function refreshProcessStatuses() {
    const current = programRef.current;
    if (!current.outputDir.trim()) {
      return;
    }
    const result = await readProcessStatuses(current);
    // Dropped when it failed, or when the output directory has changed
    // meanwhile
    if (result !== null && programRef.current.outputDir === current.outputDir) {
      applyProcessStatuses(result);
    }
  }

  // The poll of the process statuses, while the program has an output
  // directory. React runs this effect again only when the output directory or
  // DEBASHER_MOD_DIR change, the two things a reading depends on; the other
  // edits of the program reach the reading through programRef, without
  // restarting the poll.
  useEffect(() => {

    // Another output directory holds another run: nothing of the one before
    // is shown, even while the new one does not answer. The tracking is set
    // after the empty reading, which counts as no reading of the new one
    applyProcessStatuses(NO_PROCESS_STATUSES);
    setGeneralTracking(INITIAL_GENERAL_TRACKING);

    if (!program.outputDir.trim()) {
      return;
    }

    // Set by the cleanup below: a reading still on its way then changes
    // nothing, and no next reading is asked for
    let cancelled = false;
    let timer: number | undefined;

    async function poll() {
      // Against a refused token a reading would only be refused again; the
      // chain goes on, so that the readings come back once "Retry" clears
      // the refusal
      if (!isTokenRefused()) {
        const result = await readProcessStatuses(programRef.current);
        if (cancelled) {
          return;
        }
        // A failed reading changes nothing
        if (result !== null) {
          applyProcessStatuses(result);
        }
      }
      // The next reading five seconds after this one is answered, so that a
      // slow reading never overlaps the next
      timer = window.setTimeout(poll, PROCESS_STATUS_POLL_INTERVAL_MS);
    }

    // The first reading at once, not five seconds later
    poll();

    // The cleanup, which React calls before it runs the effect again and when
    // the tab leaves the editor: stops this round of readings
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };

    // Only what a reading depends on restarts the poll (see above): the whole
    // program would restart it at every edit
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [program.outputDir, program.envVars.DEBASHER_MOD_DIR]);

  // Takes whether to delete the program state instead of setting it aside;
  // resets it and returns what the tool printed and its exit code. Throws while
  // there is a run in progress.
  async function resetProgramState(deleteState: boolean) {

    // The state of a node that runs is not to be taken from under it. The tool
    // refuses it too.
    if (isRunInProgress) {
      throw new Error(
        "Cannot reset the program state while a run is in progress. Stop the " +
        "program first."
      );
    }

    const result = await requestProgramStateReset(program, deleteState);
    await refreshProcessStatuses();
    return result;

  }

  // Takes nothing; empties the output directory and returns whether anything
  // was reset. Throws while there is a run in progress.
  async function resetOutputDir() {

    // The processes of a run, whoever launched it, may still use the files. The
    // backend refuses it too.
    if (isRunInProgress) {
      throw new Error(
        "Cannot reset the output directory while a run is in progress for " +
        "it. Wait for the run to finish, or stop it first."
      );
    }

    const cleared = await requestOutputDirReset(program);

    if (cleared) {
      // The nodes lose their color at once, without waiting for the next poll
      applyProcessStatuses(NO_PROCESS_STATUSES);
    }

    return cleared;

  }

  return {
    isRunInProgress,
    runPhase,
    runOutput,
    runEndSeen: generalTracking.sawEnd,
    runStoppedByTab: generalTracking.stoppedByTab,
    runLaunchedByTab: generalTracking.launchedByTab,
    processStatuses,
    nodeNotices,
    residentPhase,
    startProgramRun,
    validateProgram,
    checkProgramOptions,
    runTests,
    stopRun,
    killResidentProgram,
    resetOutputDir,
    resetProgramState,
  };

}
