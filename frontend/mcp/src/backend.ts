import * as execution from "../../src/api/executionApi";
import * as processes from "../../src/api/processApi";
import * as programFiles from "../../src/api/programFilesApi";
import * as storage from "../../src/storage/programStorage";

// The backend as the MCP server reaches it: the functions of the frontend's
// own clients of the backend (src/api/ and src/storage/), gathered in one
// object, so that the MCP server sends the requests that the editor sends,
// and that a test hands the MCP tools a fake one instead.

export const httpBackend = {
  loadProgram: storage.loadProgram,
  saveProgram: storage.saveProgram,
  importProgram: storage.importProgram,
  fetchProcessNameProblem: processes.fetchProcessNameProblem,
  suggestProcessNames: processes.suggestProcessNames,
  getProcessInfo: processes.getProcessInfo,
  suggestNodes: processes.suggestNodes,
  getNodeInfo: processes.getNodeInfo,
  getNodeReference: processes.getNodeReference,
  getInheritedHooks: processes.getInheritedHooks,
  validateProgram: execution.validateProgram,
  runTests: execution.runTests,
  checkProgramOptions: execution.checkProgramOptions,
  fetchProgramStatus: execution.fetchProgramStatus,
  getProcessStatuses: execution.getProcessStatuses,
  runProgram: execution.runProgram,
  checkLaunch: execution.checkLaunch,
  stopProgram: execution.stopProgram,
  killProgram: execution.killProgram,
  getProcessStdout: execution.getProcessStdout,
  getProcessSchedOut: execution.getProcessSchedOut,
  getProcessOpts: execution.getProcessOpts,
  getProcessResolvedOptions: execution.getProcessResolvedOptions,
  getProcessTasks: execution.getProcessTasks,
  resetOutputDir: execution.resetOutputDir,
  resetProgramState: execution.resetProgramState,
  inspectNode: execution.inspectNode,
  takeSnapshot: execution.takeSnapshot,
  restartNode: execution.restartNode,
  relaunchNode: execution.relaunchNode,
  wasLaunchedWithNoHoldFifos: execution.wasLaunchedWithNoHoldFifos,
  writeResidentFifo: execution.writeResidentFifo,
  readResidentFifo: execution.readResidentFifo,
  getFileTree: programFiles.getFileTree,
  getFileContent: programFiles.getFileContent,
  writeFileContent: programFiles.writeFileContent,
  deleteEntry: programFiles.deleteEntry,
  moveEntry: programFiles.moveEntry,
};

export type Backend = typeof httpBackend;

/**
 * Takes the URL of the backend and a function that says where the token came
 * from; returns nothing, and makes every later fetch send a relative URL to the
 * backend at `url`. A request that cannot reach the backend, or that the
 * backend refuses for its token, then fails with an error that says so.
 */
export function sendRequestsTo(url: string, tokenHint: () => string = () => ""): void {
  // The frontend's clients name the backend by a path relative to the page
  // that serves them ("/api/..."), and under Node.js there is no page. They
  // add the token themselves (see apiFetch)
  const base = new URL(url);
  const nodeFetch = globalThis.fetch;
  globalThis.fetch = async (input, init) => {
    let response: Response;
    try {
      response = await nodeFetch(typeof input === "string" ? new URL(input, base) : input, init);
    } catch (err) {
      // fetch fails only when no answer came at all.
      throw new Error(`Cannot reach the backend at ${base.origin}: is debasher_webui running there? (${err})`);
    }
    // tokenHint says where the token came from
    if (response.status === 401) {
      throw new Error(`The backend at ${base.origin} refused the request: it carries no valid token. ${tokenHint()}`);
    }
    return response;
  };
}
