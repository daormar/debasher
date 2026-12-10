import type { ComponentProps } from "react";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import ProcessNode from "./ProcessNode";
import { convertProgramToReactFlowNodes } from "../adapters/reactFlowAdapter";
import { ProgramProvider } from "../store/ProgramContext";
import { createEmptyProgram } from "../storage/programStorage";
import { createOption } from "../models/option";
import { createProcess, type ProgramProcess } from "../models/process";
import type { Program } from "../models/program";
import { getGroupColor } from "../utils/groupColor";

// A handle of the canvas library needs the canvas around it; this stand-in
// shows what the canvas node gives it
vi.mock("@xyflow/react", async importOriginal => ({
  ...(await importOriginal<typeof import("@xyflow/react")>()),
  Handle: ({ id, isConnectable, style }: { id: string; isConnectable: boolean; style?: object }) => (
    <div data-testid={`handle-${id}`} data-connectable={String(isConnectable)} style={style} />
  ),
}));

// What the store reads of a run (the statuses and the notices of the nodes),
// given by a test on top of the store
const runState = vi.hoisted(() => ({ overrides: {} as Record<string, unknown> }));
vi.mock("../store/ProgramContext", async importOriginal => {
  const actual = await importOriginal<typeof import("../store/ProgramContext")>();
  return { ...actual, useProgram: () => ({ ...actual.useProgram(), ...runState.overrides }) };
});

afterEach(() => {
  cleanup();
  runState.overrides = {};
});

// Takes a process and a program to put it in; renders its canvas node, as
// the canvas gives it its data, and returns the outer box of the node.
function renderNode(
  process: ProgramProcess,
  program: Program = createEmptyProgram("p"),
  drawnCopy: ProgramProcess = process
): HTMLElement {
  const withProcess = { ...program, processes: [process] };
  // The copy that the canvas node carries, refreshed only with the
  // structural key, may be older than the process of the store
  const node = convertProgramToReactFlowNodes({ ...program, processes: [drawnCopy] })[0];
  const props = { id: node.id, data: node.data, selected: false } as unknown as ComponentProps<typeof ProcessNode>;
  const { container } = render(
    <ProgramProvider initialProgram={withProcess}>
      <ProcessNode {...props} />
    </ProgramProvider>
  );
  return container.firstElementChild as HTMLElement;
}

// Takes a CSS color; returns it as the browser writes it in a style.
function normalizeColor(color: string): string {
  const probe = document.createElement("div");
  probe.style.color = color;
  return probe.style.color;
}

function makeProcess(fields: Partial<ProgramProcess> = {}): ProgramProcess {
  return { ...createProcess("w", "work", {}, () => "o"), ...fields };
}

describe("ProcessNode", () => {

  it("draws a hollow handle that takes no connection, with a tag, for an option given on the command line", () => {
    renderNode(makeProcess({
      options: [createOption("in", "-in", { commandLine: true }), createOption("out", "-outf")],
    }));

    const hollow = screen.getByTestId("handle-in");
    expect(hollow.dataset.connectable).toBe("false");
    expect(hollow.style.background).toBe("rgb(255, 255, 255)");
    const tag = document.querySelector("[data-value-source]") as HTMLElement;
    expect(tag.dataset.valueSource).toBe("cmdline");
    expect(tag.title).toBe("Given on the command line of the program");

    const filled = screen.getByTestId("handle-out");
    expect(filled.dataset.connectable).toBe("true");
    expect(filled.style.background).toBe("");
  });

  it("draws a double border for a process of several tasks, and a single one otherwise", () => {
    const array = renderNode(makeProcess({ optionsHandler: { mode: "array", arrayCode: "", language: "bash" } }));
    expect(array.style.outline).not.toBe("");
    cleanup();

    const standard = renderNode(makeProcess());
    expect(standard.style.outline).toBe("");
  });

  it("draws a dashed border for a process with a manual options handler", () => {
    const manual = renderNode(makeProcess({ optionsHandler: { mode: "manual", manualCode: "" } }));
    expect(manual.style.border).toContain("dashed");
  });

  it("draws the border of a process of a group in its color, with the name of its program", () => {
    const groupSource = { programName: "lib", groupId: "g1", groupSize: 2 };
    const node = renderNode(makeProcess({ groupSource }));

    expect(node.style.border).toContain(normalizeColor(getGroupColor("g1")));
    expect(screen.getByText("lib").title).toBe('Added from program "lib" via "Add program"');
  });

  it("draws its process as the store holds it, not as the copy that the canvas node carries", () => {
    const groupSource = { programName: "lib", groupId: "g1", groupSize: 2 };
    const node = renderNode(makeProcess(), createEmptyProgram("p"), makeProcess({ groupSource }));

    // The group was dissolved in the store; the copy still has it
    expect(node.style.border).not.toContain(normalizeColor(getGroupColor("g1")));
    expect(screen.queryByText("lib")).toBeNull();
  });

  it("draws an input that the class of its node reads by name as a configuration option", () => {
    renderNode(
      makeProcess({
        nodeKind: "ProgramLauncher",
        options: [createOption("pfile", "-pfile", { value: "batch.sh" }), createOption("req", "-requests")],
      }),
      createEmptyProgram("p", "resident")
    );

    const pfile = screen.getByTestId("handle-pfile");
    expect(pfile.dataset.connectable).toBe("false");
    expect(pfile.style.background).toBe("rgb(255, 255, 255)");
    expect((document.querySelector("[data-value-source]") as HTMLElement).dataset.valueSource).toBe("fixed");
    expect(screen.getByTestId("handle-req").dataset.connectable).toBe("true");
  });

  it("shows no group in a resident program", () => {
    const groupSource = { programName: "lib", groupId: "g1", groupSize: 2 };
    const node = renderNode(
      makeProcess({ groupSource, nodeKind: "FBPProcess" }),
      createEmptyProgram("p", "resident")
    );

    expect(node.style.border).not.toContain(normalizeColor(getGroupColor("g1")));
    expect(screen.queryByText("lib")).toBeNull();
  });

});

describe("ProcessNode in a resident program", () => {

  const resident = createEmptyProgram("p", "resident");

  function makeNode(nodeKind: ProgramProcess["nodeKind"], fields: Partial<ProgramProcess> = {}): ProgramProcess {
    return makeProcess({ language: "python", nodeKind, ...fields });
  }

  const mark = (name: string) => document.querySelector(`[data-mark="${name}"]`) as HTMLElement | null;

  it("shows in the head the node kind, an initiator and a node that observes the outside world", () => {
    renderNode(makeNode("ProgramLauncher", { initiator: true }), resident);
    expect(mark("node-kind")!.dataset.nodeKind).toBe("ProgramLauncher");
    expect(mark("initiator")).not.toBeNull();
    expect(mark("observe")).not.toBeNull();
    cleanup();

    renderNode(makeNode("FBPProcess"), resident);
    expect(mark("node-kind")!.dataset.nodeKind).toBe("FBPProcess");
    expect(mark("initiator")).toBeNull();
    expect(mark("observe")).toBeNull();
  });

  it("names in the head the general program of a launcher and the directory of a watcher", () => {
    const target = () => document.querySelector("[data-node-target]") as HTMLElement | null;
    renderNode(makeNode("ProgramLauncher", { options: [createOption("pfile", "-pfile", { value: "../batch/align.sh" })] }), resident);
    expect(target()!.textContent).toBe("align.sh");
    expect(target()!.title).toBe("General program: ../batch/align.sh");
    cleanup();

    renderNode(makeNode("ProgramLauncher", { options: [createOption("pfile", "-pfile")] }), resident);
    expect(target()!.dataset.nodeTarget).toBe("missing");
    cleanup();

    // On the command line, the value that the next launch gives it
    const watcher = makeNode("DirectoryWatcher", { options: [createOption("w", "-watchdir", { commandLine: true })] });
    renderNode(watcher, { ...resident, programOptions: { "-watchdir": "/data/in" } });
    expect(target()!.textContent).toBe("in");
    cleanup();

    renderNode(makeNode("FBPProcess"), resident);
    expect(target()).toBeNull();
  });

  it("dims the notice of a node while its process does not run", () => {
    const notice = { process: "work", task: null, level: "warning" as const, text: "slow input", set_at: null };

    runState.overrides = { nodeNotices: [notice], processStatuses: { work: "IN-PROGRESS" } };
    renderNode(makeNode("FBPProcess"), resident);
    expect(mark("notice")!.dataset.level).toBe("warning");
    expect(mark("notice")!.dataset.dimmed).toBeUndefined();
    cleanup();

    runState.overrides = { nodeNotices: [notice], processStatuses: { work: "FINISHED" } };
    renderNode(makeNode("FBPProcess"), resident);
    expect(mark("notice")!.dataset.dimmed).toBe("true");
  });

  it("marks an external input, and a business output that no edge leaves, from the edges of the store", () => {
    const node = makeNode("FBPProcess", {
      options: [
        createOption("ext", "-ext", { channel: "fifo", fifoTag: "external", value: "w_ext" }),
        createOption("out", "-outf", { direction: "output", channel: "fifo", value: "w_out" }),
        createOption("in", "-in"),
      ],
    });
    renderNode(node, resident);
    expect(mark("externalInput")).not.toBeNull();
    expect(mark("readOutside")).not.toBeNull();
    cleanup();

    // A self-loop, in the store only: the copy that the canvas node carries is
    // the same, since an edge does not change the structural key
    const edge = { id: "e", sourceProcessId: "w", sourceOptionId: "out", targetProcessId: "w", targetOptionId: "in" };
    renderNode(node, { ...resident, edges: [edge] });
    expect(mark("readOutside")).toBeNull();
  });

  it("lets only a business output and an input that a connection can reach take a connection", () => {
    renderNode(makeNode("FBPProcess", {
      options: [
        createOption("in", "-in"),
        createOption("out", "-outf", { direction: "output", channel: "fifo", value: "w_out" }),
        createOption("n", "-n", { commandLine: true }),
        createOption("ext", "-ext", { channel: "fifo", fifoTag: "external", value: "w_ext" }),
      ],
    }), resident);

    expect(screen.getByTestId("handle-in").dataset.connectable).toBe("true");
    expect(screen.getByTestId("handle-out").dataset.connectable).toBe("true");
    expect(screen.getByTestId("handle-n").dataset.connectable).toBe("false");
    expect(screen.getByTestId("handle-ext").dataset.connectable).toBe("false");
  });

  it("draws the flag -no-hold-fifos among the options of the Supervisor", () => {
    renderNode(makeNode("Supervisor"), resident);
    expect(screen.getByTestId("handle-supervisor:no-hold-fifos").dataset.connectable).toBe("false");
    expect(screen.getByText("-no-hold-fifos")).toBeTruthy();
  });

});
