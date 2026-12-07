import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import CanvasLegend from "./CanvasLegend";
import { GENERAL_STATUS_MEANINGS, RESIDENT_STATUS_MEANINGS } from "../models/processStatus";

afterEach(cleanup);

describe("CanvasLegend", () => {

  it("explains each status and what the canvas of a general program draws", () => {
    render(<CanvasLegend programType="general" />);

    for (const { status } of GENERAL_STATUS_MEANINGS) {
      expect(screen.getByText(status)).toBeTruthy();
    }
    expect(screen.getByText("Dashed: manual mode.")).toBeTruthy();
    expect(screen.getByText(/a group brought in by "Add program"/)).toBeTruthy();
    expect(screen.queryByText("An initiator: rounds start there.")).toBeNull();
  });

  it("explains each status and the marks of the nodes of a resident program, which has no groups", () => {
    render(<CanvasLegend programType="resident" />);

    for (const { status } of RESIDENT_STATUS_MEANINGS) {
      expect(screen.getByText(status)).toBeTruthy();
    }
    expect(screen.getByText("An initiator: rounds start there.")).toBeTruthy();
    expect(screen.queryByText("Dashed: manual mode.")).toBeNull();
    expect(screen.queryByText(/a group brought in by "Add program"/)).toBeNull();
  });

  it("folds and opens again from its button", () => {
    const { container } = render(<CanvasLegend programType="general" />);
    const legend = container.firstElementChild as HTMLElement;

    fireEvent.click(screen.getByRole("button", { name: /Legend/ }));
    expect(legend.dataset.legend).toBe("folded");
    expect(screen.queryByText("Dashed: manual mode.")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: /Legend/ }));
    expect(legend.dataset.legend).toBe("open");
    expect(screen.getByText("Dashed: manual mode.")).toBeTruthy();
  });

});
