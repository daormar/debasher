import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import Dialog, { DialogButtons } from "./Dialog";

afterEach(cleanup);

describe("Dialog", () => {

  it("is a dialog named by its title, also one opened from another", () => {
    render(
      <Dialog title="Outer" titleControls={<button>Prompt</button>} style={{ width: 300 }}>
        <p>outer text</p>
        <Dialog title={<span>Inner</span>} style={{ width: 200 }}>
          <p>inner text</p>
        </Dialog>
      </Dialog>
    );

    const outer = screen.getByRole("dialog", { name: "Outer" });
    expect(within(outer).getByText("outer text")).toBeInTheDocument();
    expect(within(outer).getByRole("button", { name: "Prompt" })).toBeInTheDocument();

    const inner = screen.getByRole("dialog", { name: "Inner" });
    expect(within(inner).getByText("inner text")).toBeInTheDocument();
    expect(within(inner).queryByText("outer text")).toBeNull();
  });

  it("takes the size and the style of its own over those of the frame", () => {
    render(<Dialog title="Wide" style={{ width: 300, gap: 12 }}>text</Dialog>);

    expect(screen.getByRole("dialog")).toHaveStyle({ width: "300px", gap: "12px", padding: "16px" });
  });

  it("breaks a title without spaces instead of widening the box", () => {
    render(<Dialog title={"x".repeat(200)} style={{ width: 300 }}>text</Dialog>);

    expect(screen.getByRole("heading")).toHaveStyle({ overflowWrap: "anywhere" });
  });

});

describe("DialogButtons", () => {

  it("shows its buttons in one row, at the right", () => {
    render(<DialogButtons><button>Cancel</button><button>Save</button></DialogButtons>);

    const row = screen.getByRole("button", { name: "Save" }).parentElement!;
    expect(row).toHaveStyle({ display: "flex", justifyContent: "flex-end" });
    expect(within(row).getByRole("button", { name: "Cancel" })).toBeInTheDocument();
  });

});
