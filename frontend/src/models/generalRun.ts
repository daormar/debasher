// The run phase of a general program (see "Following a run" in
// doc/design_doc_webui.md), derived from the process statuses of each
// reading, whoever launched the run, and from the requests of the tab not
// answered yet.

// A request of this tab to launch the program, or to stop or kill it, that
// has not been answered yet: the run phase of either program type shows it
// until the answer comes.
export type RunRequest = "launching" | "stopping";

export type GeneralRunPhase =
  | "idle"
  | "running"
  | "finished"
  | "unfinished"
  | RunRequest;

// The run log that the backend writes in the output directory, with what
// debasher_exec printed (_RUN_LOG_NAME in api/routers/execution.py).
export const RUN_LOG_NAME = ".debasher_webui_run.log";

// What the readings leave: the phase they derive, and what the next reading
// needs to know.
export interface GeneralRunTracking {
  phase: Exclude<GeneralRunPhase, "stopping">;
  // Readings in a row that do not report the run in progress.
  quietReadings: number;
  // Whether the tab saw the run end, going from "launching" or "running" to
  // "finished" or "unfinished": only then is the end shown.
  sawEnd: boolean;
  // Whether "Stop program" of this tab ended the run, which then did not
  // finish because it was stopped, not because of an error.
  stoppedByTab: boolean;
  // Whether this tab launched the run, whose output the run log then holds.
  launchedByTab: boolean;
}

export const INITIAL_GENERAL_TRACKING: GeneralRunTracking = {
  phase: "idle",
  quietReadings: 0,
  sawEnd: false,
  stoppedByTab: false,
  launchedByTab: false,
};

// A launch of the tab has started a run: "launching" until the first reading
// that reports the run in progress, or two readings that do not, when the run
// ended or failed at once. A reading between the answer of /run and the moment
// debasher_exec takes the lock of the output directory reports no run in
// progress: after an earlier run, one such reading would end the launch with
// the "finished" or "unfinished" of that run, and with none, with "idle".
export const LAUNCHED_GENERAL_TRACKING: GeneralRunTracking = {
  phase: "launching",
  quietReadings: 0,
  sawEnd: false,
  stoppedByTab: false,
  launchedByTab: true,
};

// How many readings in a row that do not report the run in progress it takes
// to say that a run did not finish. Under Slurm, debasher_status takes a job
// for ended when squeue fails, as it does for a controller that does not
// answer for a moment; such a false end shows a process that did not finish,
// so "finished" needs one reading.
const QUIET_READINGS = 2;

// Takes the tracking when a stop of the tab is answered; returns the one to go
// on with, in which the next quiet reading settles the phase: the stop has ended
// debasher_exec and every process.
export function markTrackingStopped(prev: GeneralRunTracking): GeneralRunTracking {
  return { ...prev, quietReadings: QUIET_READINGS - 1, stoppedByTab: true };
}

// Takes the status of each process; returns the phase of a run that is not in
// progress.
function findSettledPhase(statuses: Record<string, string>): GeneralRunTracking["phase"] {
  const values = Object.values(statuses);
  if (values.length === 0) {
    return "idle";
  }
  return values.every(status => status === "FINISHED") ? "finished" : "unfinished";
}

// Takes the tracking so far and a reading, the status of each process and
// whether debasher_status reports a run in progress; returns the tracking after
// the reading.
export function advanceGeneralTracking(
  prev: GeneralRunTracking,
  statuses: Record<string, string>,
  runInProgress: boolean
): GeneralRunTracking {

  // A run in progress is a run that nothing has stopped yet, and one that
  // starts after the end of another is not one that the tab launched
  if (runInProgress) {
    const sameRun = prev.phase === "launching" || prev.phase === "running";
    return {
      phase: "running",
      quietReadings: 0,
      sawEnd: false,
      stoppedByTab: false,
      launchedByTab: sameRun && prev.launchedByTab,
    };
  }

  const quietReadings = prev.quietReadings + 1;
  const settled = findSettledPhase(statuses);
  const following = prev.phase === "launching" || prev.phase === "running";

  // A launch waits for two quiet readings whatever they show; any other
  // phase waits for them only to say "unfinished".
  const waits = prev.phase === "launching" || settled === "unfinished";
  if (waits && quietReadings < QUIET_READINGS) {
    return { ...prev, quietReadings };
  }

  const sawEnd = following
    ? settled !== "idle"
    : prev.sawEnd && settled === prev.phase;

  return { ...prev, phase: settled, quietReadings, sawEnd };

}

// Takes the tracking and the request of the tab not answered yet, or null;
// returns the run phase that the tab shows, that of the request first.
export function getGeneralRunPhase(
  tracking: GeneralRunTracking,
  request: RunRequest | null
): GeneralRunPhase {
  return request ?? tracking.phase;
}

// Takes the run phase and whether the tab saw the run end; returns whether the
// indicator of the run is shown. The end of a run that the tab did not see is
// not: a program may be opened with the results of an old run.
export function showsGeneralIndicator(phase: GeneralRunPhase, sawEnd: boolean): boolean {
  if (phase === "launching" || phase === "running" || phase === "stopping") {
    return true;
  }
  return (phase === "finished" || phase === "unfinished") && sawEnd;
}

// Takes a program and whether there is a run in progress; returns the message
// shown when leaving the editor, which says where the run lives and how to find
// it again, or null without a run in progress.
export function getRunGoesOnMessage(
  program: { name: string; outputDir: string; programType: "general" | "resident" },
  isRunInProgress: boolean
): string | null {

  if (!isRunInProgress) {
    return null;
  }

  return program.programType === "resident"
    ? `${program.name} is live in ${program.outputDir}. Load the program ` +
      "again to observe it or stop it."
    : `The run of ${program.name} goes on in ${program.outputDir}. Load the ` +
      "program again to follow it or stop it.";

}
