import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import TalkToFifosDialog from "./TalkToFifosDialog";
import { createOption } from "../models/option";
import { createProcess } from "../models/process";
import { ProgramProvider } from "../store/ProgramContext";
import { createEmptyProgram } from "../storage/programStorage";

afterEach(cleanup);

describe("TalkToFifosDialog", () => {

  it("offers the unconnected FIFOs of each direction, and starts with one of each", () => {
    const process = {
      ...createProcess("p", "echo", {}, () => "o"),
      options: [
        createOption("in", "-inf", { channel: "fifo", value: "in_fifo" }),
        createOption("out", "-outf", { direction: "output", channel: "fifo", value: "out_fifo" }),
      ],
    };
    render(
      <ProgramProvider initialProgram={{ ...createEmptyProgram("p"), processes: [process] }}>
        <TalkToFifosDialog onClose={() => {}} />
      </ProgramProvider>
    );

    const [input, output] = screen.getAllByRole("combobox") as HTMLSelectElement[];
    expect([...input.options].map(option => option.text)).toEqual(["(select input fifo)", "echo: -inf"]);
    expect([...output.options].map(option => option.text)).toEqual(["(select output fifo)", "echo: -outf"]);

    const start = screen.getByRole("button", { name: "Start" });
    fireEvent.change(input, { target: { value: "in" } });
    expect(start).toBeDisabled();
    fireEvent.change(output, { target: { value: "out" } });
    fireEvent.click(start);

    expect(screen.getByText(/Input:/)).toHaveTextContent("Input: echo -inf");
    expect(screen.getByText(/Output:/)).toHaveTextContent("Output: echo -outf");
  });

});
