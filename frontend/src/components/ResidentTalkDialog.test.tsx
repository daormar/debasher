import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import ResidentTalkDialog from "./ResidentTalkDialog";
import { createOption } from "../models/option";
import type { ProgramOption } from "../models/option";
import type { ProgramProcess } from "../models/process";
import type { ResidentFifoRead } from "../models/residentTalk";
import { createEmptyProgram } from "../storage/programStorage";

// The program of the store, and the requests to the backend, set by each test
const store = vi.hoisted(() => ({ current: {} as Record<string, unknown> }));
const api = vi.hoisted(() => ({ readResidentFifo: vi.fn(), writeResidentFifo: vi.fn() }));

vi.mock("../store/ProgramContext", () => ({ useProgram: () => store.current }));
vi.mock("../api/executionApi", () => api);

// The reads on their way, which each test answers when it wants
let pendingReads: ((read: ResidentFifoRead) => void)[] = [];

beforeEach(() => {
  pendingReads = [];
  api.readResidentFifo.mockImplementation(() => new Promise(resolve => { pendingReads.push(resolve); }));
  api.writeResidentFifo.mockResolvedValue({ ok: true });
});

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

const EXTERNAL_INPUT = createOption("ext", "-ext", { channel: "fifo", fifoTag: "external" });
const FREE_OUTPUT = createOption("free", "-outfree", { channel: "fifo", direction: "output" });

// Takes the options of the one node; opens the dialog on a resident program
// with that node, and lets the reading loop send its first read.
async function openDialog(options: ProgramOption[] = [EXTERNAL_INPUT, FREE_OUTPUT]) {
  const node = { id: "n", name: "Node", nodeKind: "FBPProcess", optionsHandler: { mode: "standard" }, options };
  store.current = { programOfRun: { ...createEmptyProgram("p", "resident"), processes: [node as unknown as ProgramProcess] } };
  render(<ResidentTalkDialog onClose={() => {}} />);
  await act(async () => {});
}

const transcript = () => screen.getByTestId("talk-transcript").textContent ?? "";

// Takes what a read answers; answers the oldest read on its way with it, and
// lets the loop go on.
async function answerRead(read: ResidentFifoRead) {
  const answer = pendingReads.shift()!;
  await act(async () => { answer(read); });
}

const dataRead = (payload: unknown): ResidentFifoRead => ({ envelope: { type: "DATA", seq: null, payload } });

async function sendText(text: string) {
  fireEvent.change(screen.getByRole("textbox"), { target: { value: text } });
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Send" })); });
}

describe("ResidentTalkDialog", () => {

  it("writes with no output to read, and reads with no input to write into", async () => {
    await openDialog([EXTERNAL_INPUT]);
    expect(screen.getByText("Not reading.")).toBeInTheDocument();
    await sendText("1");
    expect(transcript()).toBe("> Node -ext: 1");
    expect(api.readResidentFifo).not.toHaveBeenCalled();
    cleanup();

    await openDialog([FREE_OUTPUT]);
    expect((screen.getByRole("textbox") as HTMLTextAreaElement).disabled).toBe(true);
    await answerRead(dataRead("out"));
    expect(transcript()).toBe('< Node -outfree: "out"');
  });

  it("writes while a read waits, never after it", async () => {
    await openDialog();
    expect(pendingReads).toHaveLength(1);

    await sendText("1");

    expect(transcript()).toBe("> Node -ext: 1");
    expect(pendingReads).toHaveLength(1);
  });

  it("reads again at once after a read that found nothing in time", async () => {
    await openDialog();

    await answerRead({ timedOut: true });

    expect(pendingReads).toHaveLength(1);
    expect(api.readResidentFifo).toHaveBeenCalledTimes(2);
    expect(transcript()).toBe("");
  });

  it("shows on Pause the message of the read in flight, and takes nothing more", async () => {
    await openDialog();
    fireEvent.click(screen.getByRole("button", { name: "Pause reading" }));
    expect(screen.getByText("Reading paused: nothing is taken from the output.")).toBeInTheDocument();

    await answerRead(dataRead(5));

    expect(transcript()).toBe("< Node -outfree: 5");
    expect(api.readResidentFifo).toHaveBeenCalledTimes(1);
  });

  it("pauses the reading on a line that its writer left cut", async () => {
    await openDialog();

    await answerRead({ error: "A line was cut: its writer stopped in the middle of it" });

    expect(screen.getByText(/A line was cut/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Resume reading" })).toBeInTheDocument();
    expect(api.readResidentFifo).toHaveBeenCalledTimes(1);
  });

  it("keeps one transcript in the order in which things happened", async () => {
    await openDialog();

    await sendText("1");
    await answerRead(dataRead(1));
    await sendText("2");
    await answerRead(dataRead(3));

    expect(transcript()).toBe(["> Node -ext: 1", "< Node -outfree: 1", "> Node -ext: 2", "< Node -outfree: 3"].join("\n"));
  });

});
