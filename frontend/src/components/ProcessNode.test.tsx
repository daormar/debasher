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

afterEach(cleanup);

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
