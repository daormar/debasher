import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import ProcessNameDialog from "./ProcessNameDialog";
import { fetchProcessNameProblem } from "../api/processApi";

// Whether the engine takes a name is a question for the backend; the
// suggestions of the preamble are none
vi.mock("../api/processApi", async importOriginal => ({
  ...(await importOriginal<typeof import("../api/processApi")>()),
  fetchProcessNameProblem: vi.fn(),
  suggestProcessNames: vi.fn().mockResolvedValue([]),
}));

afterEach(cleanup);

describe("ProcessNameDialog", () => {

  it("shows the reason that the backend gives for a name the engine refuses, and adds nothing", async () => {
    vi.mocked(fetchProcessNameProblem).mockResolvedValue('it ends in "_post", the suffix of a method of a process: choose a name that does not end in it.');
    const onConfirm = vi.fn();
    render(
      <ProcessNameDialog
        title="Add process"
        confirmLabel="Add"
        existingNames={[]}
        preamble=""
        envVars={{}}
        onConfirm={onConfirm}
        onClose={vi.fn()}
      />
    );

    fireEvent.change(screen.getByRole("combobox"), { target: { value: "count_post" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));

    expect((await screen.findByRole("alert")).textContent).toBe(
      '"count_post" cannot name a process: it ends in "_post", the suffix of a method of a process: choose a name that does not end in it.'
    );
    expect(onConfirm).not.toHaveBeenCalled();
  });

});
