import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import EdgeContextMenu from "./EdgeContextMenu";
import ProcessContextMenu, { isProcessAction } from "./ProcessContextMenu";

afterEach(cleanup);

const labels = () => screen.getAllByRole("button").map(button => button.textContent);

describe("EdgeContextMenu", () => {

  it("lists its actions where it was opened, and gives the one clicked", () => {
    const actions = [
      { label: "Show as label", edgeIds: ["e"], display: "label" as const },
      { label: "Show as line", edgeIds: ["e"], display: "line" as const },
    ];
    const onSelect = vi.fn();
    render(<EdgeContextMenu x={30} y={40} actions={actions} onSelect={onSelect} onClose={() => {}} />);

    expect(labels()).toEqual(["Show as label", "Show as line"]);
    expect(screen.getByRole("button", { name: "Show as line" }).parentElement).toHaveStyle({
      position: "fixed", left: "30px", top: "40px",
    });
    fireEvent.click(screen.getByRole("button", { name: "Show as line" }));
    expect(onSelect).toHaveBeenCalledWith(actions[1]);
  });

  it("closes with a click outside it, not with one inside", () => {
    const onClose = vi.fn();
    render(
      <EdgeContextMenu
        x={0}
        y={0}
        actions={[{ label: "Show as line", edgeIds: ["e"], display: "line" }]}
        onSelect={() => {}}
        onClose={onClose}
      />
    );

    fireEvent.mouseDown(screen.getByRole("button"));
    expect(onClose).not.toHaveBeenCalled();
    fireEvent.mouseDown(document.body);
    expect(onClose).toHaveBeenCalled();
  });

});

describe("ProcessContextMenu", () => {

  function renderMenu(changes: Partial<React.ComponentProps<typeof ProcessContextMenu>> = {}) {
    const onSelect = vi.fn();
    render(
      <ProcessContextMenu
        x={0}
        y={0}
        isPending={false}
        isResident={false}
        residentInspections={[]}
        onSelect={onSelect}
        onClose={() => {}}
        nodeActions={[]}
        {...changes}
      />
    );
    return onSelect;
  }

  it("lists the inspections, the actions on the process, its test and that of the canvas, in order", () => {
    const onAddTest = vi.fn();
    const onWiring = vi.fn();
    const onSelect = renderMenu({
      isResident: true,
      residentInspections: [{ label: "Show node state", action: "node-state", disabled: false }],
      nodeActions: [{ label: "Restart node", action: "restart", disabled: false, destructive: true }],
      onAddTest,
      canvasAction: { label: "Hide Supervisor wiring", onSelect: onWiring },
    });

    expect(labels()).toEqual([
      "Show options", "Show stdout", "Show scheduler output", "Show inputs and outputs",
      "Show node state", "Restart node", "Add test", "Hide Supervisor wiring",
    ]);

    fireEvent.click(screen.getByRole("button", { name: "Show stdout" }));
    fireEvent.click(screen.getByRole("button", { name: "Show node state" }));
    fireEvent.click(screen.getByRole("button", { name: "Restart node" }));
    expect(onSelect.mock.calls).toEqual([["stdout"], ["node-state"], ["restart"]]);
    fireEvent.click(screen.getByRole("button", { name: "Add test" }));
    expect(onAddTest).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: "Hide Supervisor wiring" }));
    expect(onWiring).toHaveBeenCalledTimes(1);

    expect(screen.getByRole("button", { name: "Restart node" })).toHaveStyle({ color: "#c0392b" });
    expect(screen.getByRole("button", { name: "Add test" })).toHaveStyle({ borderTop: "1px solid #eee" });
    expect(screen.getByRole("button", { name: "Show stdout" })).not.toHaveStyle({ borderTop: "1px solid #eee" });
  });

  it("offers Watch FIFO in a general program, and no other group that it is not given", () => {
    renderMenu();

    expect(labels()).toEqual([
      "Show options", "Show stdout", "Show scheduler output", "Show inputs and outputs", "Watch FIFO",
    ]);
  });

  it("takes no click on an action while another is pending, but for that of the canvas", () => {
    renderMenu({
      isPending: true,
      nodeActions: [{ label: "Stop process", action: "stop", disabled: false, destructive: true }],
      onAddTest: () => {},
      canvasAction: { label: "Show Supervisor wiring", onSelect: () => {} },
    });

    for (const button of screen.getAllByRole("button")) {
      if (button.textContent === "Show Supervisor wiring") {
        expect(button).toBeEnabled();
      } else {
        expect(button).toBeDisabled();
      }
    }
  });

  it("disables an action that is disabled on its own", () => {
    renderMenu({
      residentInspections: [{ label: "Show batch runs", action: "batch-runs", disabled: true }],
      nodeActions: [{ label: "Stop process", action: "stop", disabled: true, destructive: true }],
    });

    expect(screen.getByRole("button", { name: "Show batch runs" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Stop process" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Show options" })).toBeEnabled();
  });

});

describe("isProcessAction", () => {

  it("tells the actions on the process itself, which read no task, from those on a task", () => {
    expect((["stop", "restart", "relaunch", "batch-runs"] as const).every(isProcessAction)).toBe(true);
    expect((["stdout", "sched-out", "opts", "io", "watch-fifo", "node-state"] as const).some(isProcessAction)).toBe(false);
  });

});
