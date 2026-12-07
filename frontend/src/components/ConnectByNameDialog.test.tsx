import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import ConnectByNameDialog from "./ConnectByNameDialog";

afterEach(cleanup);

const candidates = [
  { sourceProcessId: "p1", sourceOptionId: "o1", text: "count -outf" },
  { sourceProcessId: "p2", sourceOptionId: "o2", text: "split -outd" },
];

// Takes what the user types and whether to untick the box of the label
// edge; returns what the dialog connected and whether it closed.
function connectByName(typed: string, untick = false) {
  const onConnect = vi.fn();
  const onClose = vi.fn();
  render(<ConnectByNameDialog targetText="sink -inf" candidates={candidates} onConnect={onConnect} onClose={onClose} />);
  fireEvent.change(screen.getByRole("combobox"), { target: { value: typed } });
  if (untick) {
    fireEvent.click(screen.getByRole("checkbox"));
  }
  fireEvent.click(screen.getByRole("button", { name: "Connect" }));
  return { onConnect, onClose };
}

describe("ConnectByNameDialog", () => {

  it("connects the output typed, spaces around it left out, as a label edge", () => {
    const { onConnect, onClose } = connectByName("  split -outd ");
    expect(onConnect).toHaveBeenCalledWith(candidates[1], "label");
    expect(onClose).toHaveBeenCalled();
  });

  it("connects with a line when the box of the label edge is unticked", () => {
    const { onConnect } = connectByName("count -outf", true);
    expect(onConnect).toHaveBeenCalledWith(candidates[0], "line");
  });

  it("refuses a text that names no output the input can be connected to, and stays open", () => {
    const { onConnect, onClose } = connectByName("count -out");
    expect(onConnect).not.toHaveBeenCalled();
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByText('"count -out" is not an output that sink -inf can be connected to.')).toBeTruthy();
  });

});
