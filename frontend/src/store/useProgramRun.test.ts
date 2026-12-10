import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Program } from "../models/program";
import { createEmptyProgram } from "../storage/programStorage";
import { useProgramRun, type WriteProgram } from "./useProgramRun";

// The requests of the hook, answered by each test
const requests = vi.hoisted(() => ({
  getProcessStatuses: vi.fn(),
  getProgramState: vi.fn(),
  runProgram: vi.fn(),
  isTokenRefused: vi.fn(() => false),
}));

vi.mock("../api/executionApi", () => requests);
vi.mock("../api/apiFetch", () => ({ isTokenRefused: requests.isTokenRefused }));

const NOTHING = { statuses: {}, runInProgress: false, hasProgramState: false, output: "", notices: [] };

// Sends the request with the program as it is, as the store does when there
// is no conflict of digests.
const writeProgram: WriteProgram = (programToWrite, request) => request(programToWrite);

// Renders the hook on a program with the output directory `outputDir`;
// returns what renderHook returns and the ref to the latest program.
function renderRun(outputDir: string) {
  const programRef = { current: { ...createEmptyProgram("p"), outputDir } as Program };
  const rendered = renderHook(
    ({ program }) => useProgramRun(program, programRef, writeProgram),
    { initialProps: { program: programRef.current } },
  );
  return { ...rendered, programRef };
}

beforeEach(() => {
  vi.useFakeTimers();
  requests.getProcessStatuses.mockResolvedValue(NOTHING);
  requests.isTokenRefused.mockReturnValue(false);
});

afterEach(() => {
  vi.useRealTimers();
  vi.resetAllMocks();
});

describe("useProgramRun", () => {

  it("asks for the state before a launch, and launches nothing during a run", async () => {
    requests.getProgramState.mockResolvedValue("in-progress");
    const { result } = renderRun("/out");

    await expect(act(() => result.current.startProgramRun())).rejects.toThrow(
      "A run is already in progress for this output directory."
    );
    expect(requests.runProgram).not.toHaveBeenCalled();
  });

  it("shows a resident program that another launch prepares as launching", async () => {
    requests.getProcessStatuses.mockResolvedValue({
      ...NOTHING, statuses: { node: "FINISHED" }, runInProgress: true, hasProgramState: true,
    });
    const programRef = { current: { ...createEmptyProgram("p"), programType: "resident", outputDir: "/out" } as Program };
    const { result } = renderHook(() => useProgramRun(programRef.current, programRef, writeProgram));

    await act(() => vi.advanceTimersByTimeAsync(0));

    expect(result.current.residentPhase).toBe("launching");
  });

  it("reads the process statuses at once, then every five seconds", async () => {
    renderRun("/out");
    await act(() => vi.advanceTimersByTimeAsync(0));
    expect(requests.getProcessStatuses).toHaveBeenCalledTimes(1);

    await act(() => vi.advanceTimersByTimeAsync(4999));
    expect(requests.getProcessStatuses).toHaveBeenCalledTimes(1);

    await act(() => vi.advanceTimersByTimeAsync(1));
    expect(requests.getProcessStatuses).toHaveBeenCalledTimes(2);
  });

  it("drops a reading of the output directory before", async () => {
    let answerFirst: (value: unknown) => void = () => {};
    requests.getProcessStatuses.mockImplementationOnce(() => new Promise(resolve => { answerFirst = resolve; }));
    const { result, rerender, programRef } = renderRun("/before");
    await act(() => vi.advanceTimersByTimeAsync(0));

    programRef.current = { ...programRef.current, outputDir: "/now" };
    rerender({ program: programRef.current });
    await act(async () => {
      answerFirst({ ...NOTHING, statuses: { step: "FINISHED" } });
      await vi.advanceTimersByTimeAsync(0);
    });

    expect(result.current.processStatuses).toEqual({});
  });

  it("keeps what it showed when a reading fails, and still sees the run end", async () => {
    const running = { ...NOTHING, statuses: { step: "IN-PROGRESS" }, runInProgress: true };
    requests.getProcessStatuses
      .mockResolvedValueOnce(running)
      .mockResolvedValueOnce(running)
      .mockRejectedValueOnce(new Error("the backend is down"))
      .mockResolvedValue({ ...NOTHING, statuses: { step: "FINISHED" } });
    const { result } = renderRun("/out");

    await act(() => vi.advanceTimersByTimeAsync(10000));
    expect(result.current.runPhase).toBe("running");
    expect(result.current.isRunInProgress).toBe(true);
    expect(result.current.processStatuses).toEqual({ step: "IN-PROGRESS" });

    await act(() => vi.advanceTimersByTimeAsync(5000));
    expect(result.current.runPhase).toBe("finished");
    expect(result.current.runEndSeen).toBe(true);
  });

  it("asks for the next reading five seconds after the answer of the one before", async () => {
    // The first reading takes eight seconds to be answered
    requests.getProcessStatuses
      .mockImplementationOnce(() => new Promise(resolve => setTimeout(() => resolve(NOTHING), 8000)));
    renderRun("/out");

    await act(() => vi.advanceTimersByTimeAsync(12999));
    expect(requests.getProcessStatuses).toHaveBeenCalledTimes(1);

    await act(() => vi.advanceTimersByTimeAsync(1));
    expect(requests.getProcessStatuses).toHaveBeenCalledTimes(2);
  });

  it("reads again once the token is no longer refused", async () => {
    requests.isTokenRefused.mockReturnValue(true);
    renderRun("/out");
    await act(() => vi.advanceTimersByTimeAsync(10000));

    requests.isTokenRefused.mockReturnValue(false);
    await act(() => vi.advanceTimersByTimeAsync(5000));

    expect(requests.getProcessStatuses).toHaveBeenCalledTimes(1);
  });

  it("shows nothing of the output directory before while the new one does not answer", async () => {
    requests.getProcessStatuses
      .mockResolvedValueOnce({ ...NOTHING, statuses: { step: "IN-PROGRESS" }, runInProgress: true })
      .mockRejectedValue(new Error("the backend is down"));
    const { result, rerender, programRef } = renderRun("/before");
    await act(() => vi.advanceTimersByTimeAsync(0));
    expect(result.current.isRunInProgress).toBe(true);

    programRef.current = { ...programRef.current, outputDir: "/now" };
    rerender({ program: programRef.current });
    await act(() => vi.advanceTimersByTimeAsync(0));

    expect(result.current.processStatuses).toEqual({});
    expect(result.current.isRunInProgress).toBe(false);
  });

  it("reads nothing against a refused token", async () => {
    requests.isTokenRefused.mockReturnValue(true);
    renderRun("/out");

    await act(() => vi.advanceTimersByTimeAsync(10000));

    expect(requests.getProcessStatuses).not.toHaveBeenCalled();
  });

});
