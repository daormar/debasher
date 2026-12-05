import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import RunStatusIndicator from "./RunStatusIndicator";

afterEach(cleanup);

describe("RunStatusIndicator", () => {

  it("says that a run that the tab stopped was stopped, with no output of debasher_status", () => {
    render(<RunStatusIndicator phase="unfinished" stopped output="PROCESS: a ; STATUS: UNFINISHED" onHide={() => {}} />);

    expect(screen.getByText("Program stopped.")).toBeInTheDocument();
    expect(screen.queryByText(/STATUS: UNFINISHED/)).toBeNull();
  });

  it("says that a run ended with errors, with the output of debasher_status", () => {
    render(<RunStatusIndicator phase="unfinished" stopped={false} output="PROCESS: a ; STATUS: UNFINISHED" onHide={() => {}} />);

    expect(screen.getByText("Program finished with errors.")).toBeInTheDocument();
    expect(screen.getByText(/STATUS: UNFINISHED/)).toBeInTheDocument();
  });

});
