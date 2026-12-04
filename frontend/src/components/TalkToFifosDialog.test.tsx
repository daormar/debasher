import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import TalkToFifosDialog from "./TalkToFifosDialog";
import { createOption } from "../models/option";
import type { ProgramEdge } from "../models/edge";
import { createProcess, type ProgramProcess } from "../models/process";
import { ProgramProvider } from "../store/ProgramContext";
import { createEmptyProgram } from "../storage/programStorage";

// The requests of the dialog, answered by each test
const fifoRequests = vi.hoisted(() => ({
  writeFifo: vi.fn(),
  readFifo: vi.fn(),
}));

vi.mock("../api/executionApi", () => fifoRequests);

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

// Renders the dialog on a program with the process `process` and the
// connections `edges`.
function renderDialog(process: ProgramProcess, edges: ProgramEdge[] = []) {
  render(
    <ProgramProvider initialProgram={{ ...createEmptyProgram("p"), processes: [process], edges }}>
      <TalkToFifosDialog onClose={() => {}} />
    </ProgramProvider>
  );
}

describe("TalkToFifosDialog", () => {

  it("offers the unconnected FIFOs of each direction, and starts with one of each", () => {
    const process = {
      ...createProcess("p", "echo", {}, () => "o"),
      options: [
        createOption("in", "-inf", { channel: "fifo", value: "in_fifo" }),
        createOption("out", "-outf", { direction: "output", channel: "fifo", value: "out_fifo" }),
      ],
    };
    render(
      <ProgramProvider initialProgram={{ ...createEmptyProgram("p"), processes: [process] }}>
        <TalkToFifosDialog onClose={() => {}} />
      </ProgramProvider>
    );

    const [input, output] = screen.getAllByRole("combobox") as HTMLSelectElement[];
    expect([...input.options].map(option => option.text)).toEqual(["(select input fifo)", "echo: -inf"]);
    expect([...output.options].map(option => option.text)).toEqual(["(select output fifo)", "echo: -outf"]);

    const start = screen.getByRole("button", { name: "Start" });
    fireEvent.change(input, { target: { value: "in" } });
    expect(start).toBeDisabled();
    fireEvent.change(output, { target: { value: "out" } });
    fireEvent.click(start);

    expect(screen.getByText(/Input:/)).toHaveTextContent("Input: echo -inf");
    expect(screen.getByText(/Output:/)).toHaveTextContent("Output: echo -outf");
  });

  it("leaves out a connected FIFO and a fanout family", () => {
    const process = {
      ...createProcess("p", "echo", {}, () => "o"),
      options: [
        createOption("in", "-inf", { channel: "fifo", value: "in_fifo" }),
        createOption("fed", "-fed", { channel: "fifo", value: "fed_fifo" }),
        createOption("fam", "-ind-ith", { channel: "fifo", value: "ind_${i}" }),
        createOption("out", "-outf", { direction: "output", channel: "fifo", value: "out_fifo" }),
        createOption("read", "-readf", { direction: "output", channel: "fifo", value: "read_fifo" }),
      ],
    };
    const edge: ProgramEdge = {
      id: "e", sourceProcessId: "p", sourceOptionId: "read", targetProcessId: "p", targetOptionId: "fed",
    };
    renderDialog(process, [edge]);

    const [input, output] = screen.getAllByRole("combobox") as HTMLSelectElement[];
    expect([...input.options].map(option => option.text)).toEqual(["(select input fifo)", "echo: -inf"]);
    expect([...output.options].map(option => option.text)).toEqual(["(select output fifo)", "echo: -outf"]);
  });

  it("writes a line, then reads until a line comes, a read with nothing written being no error", async () => {
    const process = {
      ...createProcess("p", "echo", {}, () => "o"),
      options: [
        createOption("in", "-inf", { channel: "fifo", value: "in_fifo" }),
        createOption("out", "-outf", { direction: "output", channel: "fifo", value: "out_fifo" }),
      ],
    };
    const calls: string[] = [];
    fifoRequests.writeFifo.mockImplementation(async (_program, _process, fifo, text) => {
      calls.push(`write ${fifo} ${text}`);
      return { ok: true };
    });
    fifoRequests.readFifo
      .mockImplementationOnce(async (_program, _process, fifo) => {
        calls.push(`read ${fifo}`);
        return { timedOut: true };
      })
      .mockImplementationOnce(async (_program, _process, fifo) => {
        calls.push(`read ${fifo}`);
        return { line: "got hello" };
      });
    renderDialog(process);
    const [input, output] = screen.getAllByRole("combobox") as HTMLSelectElement[];
    fireEvent.change(input, { target: { value: "in" } });
    fireEvent.change(output, { target: { value: "out" } });
    fireEvent.click(screen.getByRole("button", { name: "Start" }));

    fireEvent.change(screen.getByPlaceholderText(/Enter to send/), { target: { value: "hello" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));

    await waitFor(() => expect(screen.getAllByRole("textbox")[0]).toHaveValue("> hello\ngot hello"));
    expect(calls).toEqual(["write in_fifo hello", "read out_fifo", "read out_fifo"]);
    expect(screen.queryByText(/timed out/i)).toBeNull();
  });

});
