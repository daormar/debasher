import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { DISK_DIGEST_POLL_INTERVAL_MS, useExternalChanges } from "./useExternalChanges";
import type { ProgramWrites } from "./useExternalChanges";
import { createEmptyProgram } from "../storage/programStorage";
import type { Program } from "../models/program";

const onDisk = (): Program => ({ ...createEmptyProgram("p"), id: "p", homeDir: "/home/p", digest: "2" });

describe("useExternalChanges", () => {

  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("decides from the program as it is when the digest is read, not when it was asked", async () => {
    let answer: (response: Response) => void = () => {};
    vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>(resolve => { answer = resolve; })));
    const programRef = { current: onDisk() };
    const savedProgramRef = { current: onDisk() };
    const writesRef = { current: { inFlight: 0, answered: 0 } as ProgramWrites };
    const loadFromDisk = vi.fn(async () => onDisk());
    const replaceWithLoaded = vi.fn();
    const { result } = renderHook(() =>
      useExternalChanges({ homeDir: "/home/p", programRef, savedProgramRef, writesRef, loadFromDisk, replaceWithLoaded })
    );

    await act(async () => {
      await vi.advanceTimersByTimeAsync(DISK_DIGEST_POLL_INTERVAL_MS);
    });
    // An edit while the digest is asked for, with no render after it.
    programRef.current = { ...programRef.current, description: "typed just now" };
    await act(async () => {
      answer(new Response(JSON.stringify({ digest: "3" })));
      await vi.advanceTimersByTimeAsync(0);
    });

    expect(loadFromDisk).not.toHaveBeenCalled();
    expect(result.current.externalDigest).toBe("3");
  });

  // A tab with nothing unsaved that has found digest 3 on disk and waits for
  // the program: `finishLoad` ends the load, with digest 4.
  async function startReload() {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ digest: "3" }))));
    let answer: (loaded: Program) => void = () => {};
    const programRef = { current: onDisk() };
    const writesRef = { current: { inFlight: 0, answered: 0 } as ProgramWrites };
    const replaceWithLoaded = vi.fn();
    const hook = renderHook(() =>
      useExternalChanges({
        homeDir: "/home/p", programRef, savedProgramRef: { current: onDisk() }, writesRef,
        loadFromDisk: () => new Promise<Program>(resolve => { answer = resolve; }), replaceWithLoaded,
      })
    );
    await act(async () => {
      await vi.advanceTimersByTimeAsync(DISK_DIGEST_POLL_INTERVAL_MS);
    });
    const loaded = { ...onDisk(), digest: "4" };
    const finishLoad = () => act(async () => {
      answer(loaded);
      await vi.advanceTimersByTimeAsync(0);
    });
    return { hook, programRef, writesRef, replaceWithLoaded, loaded, finishLoad };
  }

  it("replaces the program once it is loaded when nothing was edited meanwhile", async () => {
    const { hook, replaceWithLoaded, loaded, finishLoad } = await startReload();

    await finishLoad();

    expect(replaceWithLoaded).toHaveBeenCalledWith(loaded);
    expect(hook.result.current.externalDigest).toBeNull();
  });

  it("asks, and keeps the program, when it was edited while the one on disk loaded", async () => {
    const { hook, programRef, replaceWithLoaded, finishLoad } = await startReload();
    programRef.current = { ...programRef.current, description: "typed just now" };

    await finishLoad();

    expect(replaceWithLoaded).not.toHaveBeenCalled();
    expect(hook.result.current.externalDigest).toBe("4");
  });

  it.each([
    ["is still writing", { inFlight: 1, answered: 0 }],
    ["wrote meanwhile", { inFlight: 0, answered: 1 }],
  ])("drops a loaded program when the tab %s its own", async (_when, writes) => {
    const { hook, writesRef, replaceWithLoaded, finishLoad } = await startReload();
    Object.assign(writesRef.current, writes);

    await finishLoad();

    expect(replaceWithLoaded).not.toHaveBeenCalled();
    expect(hook.result.current.externalDigest).toBeNull();
  });

  it("drops a program loaded after the editor was left", async () => {
    const { hook, replaceWithLoaded, finishLoad } = await startReload();
    hook.unmount();

    await finishLoad();

    expect(replaceWithLoaded).not.toHaveBeenCalled();
  });

});
