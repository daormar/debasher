import { afterEach, describe, expect, it, vi } from "vitest";

import { createEmptyProgram, loadProgram, NoSavedProgram, saveProgram } from "../storage/programStorage";
import { DigestConflict } from "./digestConflict";
import {
  checkLaunch,
  fetchProgramStatus,
  getBatchRunStatus,
  getFifoMirror,
  getProcessOpts,
  getProcessSchedOut,
  getProcessStdout,
  LaunchRecordConflict,
  readFifo,
  runProgram,
  stopProcess,
  validateProgram,
  writeFifo,
} from "./executionApi";
import { FileVersionConflict } from "./fileVersionConflict";
import { getNodeInfo, fetchProcessNameProblem } from "./processApi";
import { createFolder, saveFileContent } from "./programFilesApi";

const PROGRAM = createEmptyProgram("p");

// Makes the backend answer `body`, as JSON unless it is a text, to the next
// requests; returns the mock of fetch, which keeps what they sent.
function answerWith(body: unknown, status = 200) {
  const text = typeof body === "string" ? body : JSON.stringify(body);
  const fetchMock = vi.fn(async (_input: string, _init?: RequestInit) => new Response(text, { status }));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("the requests of the clients of the backend", () => {

  it("are sent by POST, with their body as JSON", async () => {
    const fetchMock = answerWith({ hasProgramState: true });

    expect(await checkLaunch(PROGRAM)).toEqual({ hasProgramState: true });

    const [path, init] = fetchMock.mock.calls[0];
    expect(path).toBe("/api/execution/launch-check");
    expect(init?.method).toBe("POST");
    expect(new Headers(init?.headers).get("Content-Type")).toBe("application/json");
    expect(JSON.parse(String(init?.body))).toEqual(PROGRAM);
  });

  it("carry the signal that aborts a read of a FIFO", async () => {
    const fetchMock = answerWith({ line: "a" });
    const { signal } = new AbortController();

    expect(await readFifo(PROGRAM, { processName: "w", optionLabel: "-out" }, signal)).toEqual({ line: "a" });

    expect(fetchMock.mock.calls[0][1]?.signal).toBe(signal);
  });

  it("answer with the part of the answer that each client gives", async () => {
    answerWith({ output: "ok", digest: "d1", other: 1 });
    expect(await validateProgram(PROGRAM)).toEqual({ output: "ok", digest: "d1" });

    answerWith({ entries: [], other: 1 });
    expect(await createFolder("/home/me/p", "p", "data")).toEqual([]);
  });

  const program = PROGRAM;

  it.each([
    ["process-stdout", () => getProcessStdout(PROGRAM, "w", 3), { program, processName: "w", taskIndex: 3 }],
    ["process-sched-out", () => getProcessSchedOut(PROGRAM, "w", 3), { program, processName: "w", taskIndex: 3 }],
    ["process-opts", () => getProcessOpts(PROGRAM, "w", 3), { program, processName: "w", taskIndex: 3 }],
    [
      "fifo-mirror",
      () => getFifoMirror(PROGRAM, { processName: "w", optionLabel: "-out", taskIndex: 3 }),
      { program, processName: "w", optionLabel: "-out", taskIndex: 3 },
    ],
    ["batch-run-status", () => getBatchRunStatus(PROGRAM, "/runs/1"), { program, runDir: "/runs/1" }],
  ])("ask /%s for its output, with what it needs to find it", async (path, request, body) => {
    const fetchMock = answerWith({ output: "what it printed" });

    expect(await request()).toBe("what it printed");

    const [askedPath, init] = fetchMock.mock.calls[0];
    expect(askedPath).toBe(`/api/execution/${path}`);
    expect(JSON.parse(String(init?.body))).toEqual(body);

    answerWith("Internal Server Error", 500);
    await expect(request()).rejects.toThrow(/^Failed to /);
  });

});

describe("an answer of the backend that is an error", () => {

  it("gives its reason, or the message of the client without one", async () => {
    answerWith({ detail: "a run is in progress" }, 409);
    await expect(checkLaunch(PROGRAM)).rejects.toThrow(/^a run is in progress$/);

    answerWith("Internal Server Error", 500);
    await expect(checkLaunch(PROGRAM)).rejects.toThrow(/^Failed to check the launch \(500\)$/);
    await expect(getNodeInfo("", {}, "w")).rejects.toThrow(/^status 500$/);

    // The refusal of pydantic, whose detail is a list
    answerWith({ detail: [{ msg: "Field required" }] }, 422);
    await expect(checkLaunch(PROGRAM)).rejects.toThrow(/^Failed to check the launch \(422\)$/);
  });

  it("gives its reason in the clients of the status and of the names", async () => {
    answerWith({ detail: "no valid token" }, 401);
    await expect(fetchProgramStatus(PROGRAM)).rejects.toThrow(/^no valid token$/);
    await expect(fetchProcessNameProblem("w")).rejects.toThrow(/^no valid token$/);
  });

  it("give the reason of the backend for a name that the engine refuses, or null", async () => {
    answerWith({ valid: false, problem: 'it ends in "_post".' });
    await expect(fetchProcessNameProblem("a_post")).resolves.toBe('it ends in "_post".');
    answerWith({ valid: true, problem: null });
    await expect(fetchProcessNameProblem("a")).resolves.toBeNull();
  });

  it("gives its reason after what failed, or its body as it came, when saving and loading", async () => {
    answerWith({ detail: "no permission" }, 400);
    await expect(saveProgram(PROGRAM, "/d")).rejects.toThrow(/^Failed to save program: no permission$/);

    answerWith("Internal Server Error", 500);
    await expect(saveProgram(PROGRAM, "/d")).rejects.toThrow(/^Failed to save program: Internal Server Error$/);

    answerWith({ detail: "nothing there" }, 404);
    await expect(loadProgram("/d")).rejects.toThrow(NoSavedProgram);
    await expect(loadProgram("/d")).rejects.toThrow(/^Failed to load program: nothing there$/);
  });

  it("of a stop of a process carries the exit code of debasher_stop", async () => {
    const fetchMock = answerWith({ output: "not a process", exitCode: 1 });

    expect(await stopProcess(PROGRAM, "w")).toEqual({ output: "not a process", exitCode: 1 });

    expect(fetchMock.mock.calls[0][0]).toBe("/api/execution/stop-process");
    expect(JSON.parse(String(fetchMock.mock.calls[0][1]?.body))).toEqual({ program: PROGRAM, processName: "w" });
  });

  it("is returned, not thrown, by a write to a FIFO", async () => {
    answerWith({ detail: "no reader" }, 400);
    expect(await writeFifo(PROGRAM, { processName: "w", optionLabel: "-in" }, "a")).toEqual({ ok: false, error: "no reader" });
  });

});

describe("a conflict of the backend", () => {

  it("is a LaunchRecordConflict when the launch record differs", async () => {
    answerWith({ detail: { code: "launch-record", hasLaunchRecord: true } }, 409);

    const error = await runProgram(PROGRAM).catch(err => err);

    expect(error).toBeInstanceOf(LaunchRecordConflict);
    expect(error.hasLaunchRecord).toBe(true);
  });

  it("is a DigestConflict when the artifact changed, also for a launch", async () => {
    answerWith({ detail: { code: "digest", digest: "d2", message: "changed" } }, 409);

    for (const request of [saveProgram(PROGRAM, "/d"), runProgram(PROGRAM)]) {
      const error = await request.catch(err => err);
      expect(error).toBeInstanceOf(DigestConflict);
      expect(error.message).toBe("changed");
      expect(error.digest).toBe("d2");
    }
  });

  it("is a FileVersionConflict when the file changed, with no version when it is gone", async () => {
    for (const version of ["v2", null]) {
      answerWith({ detail: { code: "file-version", version, message: "changed" } }, 409);

      const error = await saveFileContent("/d", "p", "a.txt", "a", "v1").catch(err => err);

      expect(error).toBeInstanceOf(FileVersionConflict);
      expect(error.message).toBe("changed");
      expect(error.version).toBe(version);
    }
  });

  it("is an ordinary error, with its reason, when it has no code", async () => {
    answerWith({ detail: "a run is in progress" }, 409);

    for (const request of [runProgram(PROGRAM), saveProgram(PROGRAM, "/d"), saveFileContent("/d", "p", "a", "a", "v")]) {
      const error = await request.catch(err => err);
      expect(error.constructor).toBe(Error);
      expect(error.message).toContain("a run is in progress");
    }
  });

  it("is told by its code only in a 409", async () => {
    answerWith({ detail: { code: "digest", digest: "d2", message: "changed" } }, 400);

    const error = await saveProgram(PROGRAM, "/d").catch(err => err);

    expect(error.constructor).toBe(Error);
  });

});
