import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import NewProgramDialog from "./NewProgramDialog";

afterEach(cleanup);

describe("NewProgramDialog", () => {

  it("creates a general program unless another type is chosen", () => {
    const onCreate = vi.fn();
    render(<NewProgramDialog onCreate={onCreate} onClose={() => {}} />);

    expect(screen.getByRole("radio", { name: /General program/ })).toBeChecked();
    expect(screen.queryByRole("radio", { name: /Non-durable/ })).toBeNull();
    fireEvent.change(screen.getByPlaceholderText("My program"), { target: { value: " wc " } });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));

    expect(onCreate).toHaveBeenCalledWith("wc", "general", "durable");
  });

  it("asks a resident program for its durability mode, durable at first", () => {
    const onCreate = vi.fn();
    render(<NewProgramDialog onCreate={onCreate} onClose={() => {}} />);

    fireEvent.change(screen.getByPlaceholderText("My program"), { target: { value: "r" } });
    fireEvent.click(screen.getByRole("radio", { name: /Resident program/ }));
    expect(screen.getByRole("radio", { name: /^Durable/ })).toBeChecked();

    fireEvent.click(screen.getByRole("radio", { name: /Non-durable.*not worth keeping/ }));
    expect(screen.getByRole("radio", { name: /^Durable/ })).not.toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: "Create" }));

    expect(onCreate).toHaveBeenCalledWith("r", "resident", "non-durable");
  });

  it("asks for a name", () => {
    const onCreate = vi.fn();
    render(<NewProgramDialog onCreate={onCreate} onClose={() => {}} />);

    fireEvent.click(screen.getByRole("button", { name: "Create" }));

    expect(screen.getByText("Please enter a program name.")).toBeInTheDocument();
    expect(onCreate).not.toHaveBeenCalled();
  });

});
