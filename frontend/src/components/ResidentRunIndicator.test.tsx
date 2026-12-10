import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import ResidentRunIndicator from "./ResidentRunIndicator";

afterEach(cleanup);

// Takes the props of the indicator but onHide; renders it and returns the
// text that it shows.
function showText(props: Omit<Parameters<typeof ResidentRunIndicator>[0], "onHide">): string {
  render(<ResidentRunIndicator {...props} onHide={() => {}} />);
  return document.querySelector("[data-resident-phase]")!.textContent ?? "";
}

describe("ResidentRunIndicator", () => {

  it("says that a durable program stopped in order resumes with nothing lost", () => {
    expect(showText({ phase: "stopped", inOrder: true, durable: true }))
      .toContain("Program stopped in order. The next launch resumes it with nothing lost.");
  });

  it("says that a durable program stopped abruptly resumes from the checkpoints, with what the FIFOs held maybe lost", () => {
    const text = showText({ phase: "stopped", inOrder: false, durable: true });
    expect(text).toContain("Program stopped abruptly");
    expect(text).toContain("from its last checkpoint and its input log");
  });

  it("says that a non-durable program starts afresh, stopped in order or abruptly", () => {
    expect(showText({ phase: "stopped", inOrder: true, durable: false })).toContain("Program stopped: every node ended.");
    cleanup();
    const abrupt = showText({ phase: "stopped", inOrder: false, durable: false });
    expect(abrupt).toContain("Program stopped abruptly");
    expect(abrupt).toContain("initial state");
    expect(abrupt).not.toContain("checkpoint");
  });

  it("says what a program that is not stopped is doing, whatever the mode", () => {
    expect(showText({ phase: "live", inOrder: false, durable: false })).toContain("Program live");
    cleanup();
    expect(showText({ phase: "launching", inOrder: true, durable: true })).toContain("Launching program");
  });

  it("hides itself on Hide and stops nothing", () => {
    const onHide = vi.fn();
    render(<ResidentRunIndicator phase="live" inOrder={false} durable onHide={onHide} />);

    fireEvent.click(screen.getByRole("button", { name: "Hide" }));

    expect(onHide).toHaveBeenCalledTimes(1);
  });

});
