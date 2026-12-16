import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import TalkToFifosDialog from "./TalkToFifosDialog";
import { createOption } from "../models/option";
import type { ProgramEdge } from "../models/edge";
import { createProcess, type ProgramProcess } from "../models/process";
import { ProgramProvider, useProgram } from "../store/ProgramContext";
import { createEmptyProgram } from "../storage/programStorage";

// The requests of the dialog, answered by each test
const fifoRequests = vi.hoisted(() => ({
  writeFifo: vi.fn(),
  readFifo: vi.fn(),
  getProcessTasks: vi.fn(),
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

  it("offers the unconnected FIFOs of each direction, and starts with one of each", async () => {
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

    await screen.findByRole("option", { name: "echo: -inf" });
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

  it("goes by the program that runs, not by the edits of the tab made since", async () => {
    const fifo = (id: string, label: string, direction: "input" | "output") =>
      createOption(id, label, { direction, channel: direction === "output" ? "fifo" : "none", value: "x" });
    const writer = { ...createProcess("w", "writer", {}, () => "o"), options: [fifo("out", "-outf", "output"), fifo("free", "-outg", "output")] };
    const reader = { ...createProcess("r", "reader", {}, () => "o"), options: [fifo("in", "-inf", "input")] };
    const edge = { id: "e", sourceProcessId: "w", sourceOptionId: "out", targetProcessId: "r", targetOptionId: "in" };
    function RemoveConnection() {
      const { program, removeFromCanvas } = useProgram();
      return <button onClick={() => removeFromCanvas([], ["e"])}>{`${program.edges.length} connections`}</button>;
    }
    render(
      <ProgramProvider initialProgram={{ ...createEmptyProgram("p"), homeDir: "/home/p", processes: [writer, reader], edges: [edge] }}>
        <RemoveConnection />
        <TalkToFifosDialog onClose={() => {}} />
      </ProgramProvider>
    );

    fireEvent.click(screen.getByRole("button", { name: "1 connections" }));

    expect(screen.getByRole("button", { name: "0 connections" })).toBeInTheDocument();
    await screen.findByRole("option", { name: "writer: -outg" });
    expect(screen.queryByRole("option", { name: "writer: -outf" })).toBeNull();
  });

  it("offers a FIFO of an array once for each of its tasks, and talks to the task chosen", async () => {
    const worker = {
      ...createProcess("w", "worker", {}, () => "o"),
      optionsHandler: { mode: "array" as const },
      options: [
        createOption("in", "-inf", { channel: "fifo", value: "in_${task_idx}" }),
        createOption("out", "-outf", { direction: "output", channel: "fifo", value: "out_${task_idx}" }),
      ],
    };
    fifoRequests.getProcessTasks.mockResolvedValue([0, 1]);
    fifoRequests.writeFifo.mockResolvedValue({ ok: true });
    fifoRequests.readFifo.mockResolvedValue({ line: "done" });
    renderDialog(worker);

    await screen.findByRole("option", { name: "worker (task 1): -inf" });
    const [input, output] = screen.getAllByRole("combobox") as HTMLSelectElement[];
    expect([...input.options].map(option => option.text)).toEqual([
      "(select input fifo)", "worker (task 0): -inf", "worker (task 1): -inf",
    ]);
    fireEvent.change(input, { target: { value: "in:1" } });
    fireEvent.change(output, { target: { value: "out:1" } });
    fireEvent.click(screen.getByRole("button", { name: "Start" }));
    fireEvent.change(screen.getByPlaceholderText(/Enter to send/), { target: { value: "hello" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));

    await waitFor(() => expect(fifoRequests.readFifo).toHaveBeenCalled());
    expect(fifoRequests.getProcessTasks).toHaveBeenCalledWith(expect.anything(), "worker");
    expect(fifoRequests.writeFifo.mock.calls[0][1]).toEqual({ processName: "worker", optionLabel: "-inf", taskIndex: 1 });
    expect(fifoRequests.readFifo.mock.calls[0][1]).toEqual({ processName: "worker", optionLabel: "-outf", taskIndex: 1 });
  });

  it("leaves out a connected FIFO and a fanout family", async () => {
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

    await screen.findByRole("option", { name: "echo: -inf" });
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
    fifoRequests.writeFifo.mockImplementation(async (_program, fifo, text) => {
      calls.push(`write ${fifo.processName} ${fifo.optionLabel} ${text}`);
      return { ok: true };
    });
    fifoRequests.readFifo
      .mockImplementationOnce(async (_program, fifo) => {
        calls.push(`read ${fifo.processName} ${fifo.optionLabel}`);
        return { timedOut: true };
      })
      .mockImplementationOnce(async (_program, fifo) => {
        calls.push(`read ${fifo.processName} ${fifo.optionLabel}`);
        return { line: "got hello" };
      });
    renderDialog(process);
    await screen.findByRole("option", { name: "echo: -inf" });
    const [input, output] = screen.getAllByRole("combobox") as HTMLSelectElement[];
    fireEvent.change(input, { target: { value: "in" } });
    fireEvent.change(output, { target: { value: "out" } });
    fireEvent.click(screen.getByRole("button", { name: "Start" }));

    fireEvent.change(screen.getByPlaceholderText(/Enter to send/), { target: { value: "hello" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));

    await waitFor(() => expect(screen.getAllByRole("textbox")[0]).toHaveValue("> hello\ngot hello"));
    expect(calls).toEqual(["write echo -inf hello", "read echo -outf", "read echo -outf"]);
    expect(screen.queryByText(/timed out/i)).toBeNull();
  });

});
