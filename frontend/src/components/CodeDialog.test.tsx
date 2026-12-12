import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import ArrayConfigEditor from "./ArrayConfigEditor";
import CodeEditor from "./CodeEditor";
import ManualConfigEditor from "./ManualConfigEditor";
import MethodBodyEditor from "./MethodBodyEditor";
import { TEMPLATE_MARKER } from "../models/codeTemplates";
import { createOption } from "../models/option";
import { createProcess, type ProgramProcess } from "../models/process";
import { ProgramProvider, useProgram } from "../store/ProgramContext";
import { createEmptyProgram } from "../storage/programStorage";

// The editors whose dialog is a CodeDialog, with the editor of the code as a
// plain text area, which the tests can write in.
vi.mock("@uiw/react-codemirror", () => ({
  default: ({ value, onChange }: { value: string; onChange: (value: string) => void }) => (
    <textarea aria-label="code" value={value} onChange={event => onChange(event.target.value)} />
  ),
}));

afterEach(cleanup);

function work(changes: Partial<ProgramProcess> = {}): ProgramProcess {
  return { ...createProcess("w", "work", {}, () => "o"), ...changes };
}

// The process as the store holds it, shown as JSON for the test to read.
function SavedProcess() {
  const { program } = useProgram();
  return <pre data-testid="saved">{JSON.stringify(program.processes[0])}</pre>;
}

const saved = (): ProgramProcess => JSON.parse(screen.getByTestId("saved").textContent ?? "");

// Renders the editor that `makeEditor` makes for the process; returns the
// mock that the editor calls to close.
function renderEditor(process: ProgramProcess, makeEditor: (onClose: () => void) => React.ReactNode) {
  const onClose = vi.fn();
  render(
    <ProgramProvider initialProgram={{ ...createEmptyProgram("p"), processes: [process] }}>
      {makeEditor(onClose)}
      <SavedProcess />
    </ProgramProvider>
  );
  return onClose;
}

const code = () => screen.getByLabelText("code") as HTMLTextAreaElement;
const write = (text: string) => fireEvent.change(code(), { target: { value: text } });
const click = (name: string) => fireEvent.click(screen.getByRole("button", { name }));
const promptButton = () => screen.queryByRole("button", { name: /AI prompt/ });
const prompt = () => (screen.getByLabelText(/^Prompt, to copy/) as HTMLTextAreaElement).value;

describe("CodeEditor", () => {

  it("starts from the template of the process, and saves what is written", () => {
    const process = work({ options: [createOption("a", "-file", { dataType: "file" })] });
    const onClose = renderEditor(process, close => <CodeEditor process={process} onClose={close} />);

    expect(screen.getByRole("dialog", { name: "Code: work (bash)" })).toBeInTheDocument();
    expect(code().value).toContain(TEMPLATE_MARKER);
    expect(code().value).toContain("-file");

    write("work() { :; }");
    click("Save");

    expect(saved().code).toBe("work() { :; }");
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("shows saved code as it is, even when it keeps the template marker", () => {
    const process = work({ code: `work()\n{\n    # ${TEMPLATE_MARKER}\n    echo my own code\n}` });
    renderEditor(process, close => <CodeEditor process={process} onClose={close} />);

    expect(code().value).toBe(process.code);
  });

  it("keeps the code that was written, and saves nothing when cancelled", () => {
    const process = work({ code: "work() { date; }" });
    const onClose = renderEditor(process, close => <CodeEditor process={process} onClose={close} />);

    expect(code().value).toBe("work() { date; }");
    write("other");
    click("Cancel");

    expect(saved().code).toBe("work() { date; }");
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("shows the code prompt beside the code, with the request and the draft of the moment", () => {
    const process = work({ code: "work() { date; }" });
    renderEditor(process, close => <CodeEditor process={process} onClose={close} />);
    expect(screen.queryByLabelText(/^Prompt, to copy/)).toBeNull();

    fireEvent.click(promptButton()!);
    expect(prompt()).toContain("work() { date; }");

    fireEvent.change(screen.getByLabelText(/^What should the code do/), { target: { value: "count the lines" } });
    write("work() { uptime; }");
    expect(prompt()).toContain("count the lines");
    expect(prompt()).toContain("work() { uptime; }");

    fireEvent.click(promptButton()!);
    expect(screen.queryByLabelText(/^Prompt, to copy/)).toBeNull();
    expect(code().value).toBe("work() { uptime; }");
  });

});

describe("ArrayConfigEditor", () => {

  it("writes its help and its prompt in the language chosen", () => {
    const process = work({ optionsHandler: { mode: "array", arrayCode: "local array=(a b)" } });
    renderEditor(process, close => <ArrayConfigEditor process={process} onClose={close} />);

    expect(screen.getByRole("dialog", { name: "Array Configuration: work" })).toHaveTextContent("local process_spec=$2");
    fireEvent.click(promptButton()!);
    expect(prompt()).toContain("local array=(a b)");

    fireEvent.change(screen.getByLabelText("Language"), { target: { value: "python" } });
    expect(screen.getByRole("dialog")).not.toHaveTextContent("local process_spec=$2");
    expect(screen.getByRole("dialog")).toHaveTextContent("A Python file that defines tasks(run)");
    expect(prompt()).not.toContain("local array=(a b)");
  });

});

describe("ManualConfigEditor", () => {

  it("saves the code as that of the manual mode, and has no prompt", () => {
    const process = work({ optionsHandler: { mode: "manual", manualCode: "old" } });
    const onClose = renderEditor(process, close => <ManualConfigEditor process={process} onClose={close} />);

    expect(code().value).toBe("old");
    expect(promptButton()).toBeNull();
    write("new");
    click("Save");

    expect(saved().optionsHandler).toEqual({ mode: "manual", manualCode: "new" });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

});

describe("MethodBodyEditor", () => {

  it("keeps the body and the data while switching between them, with a prompt only for the body", () => {
    const process = work({ additionalMethods: { dockerImgs: ["ubuntu:24.04"] } });
    renderEditor(process, close => <MethodBodyEditor process={process} methodKey="dockerImgsCode" onClose={close} />);
    const giveAs = (value: string) => fireEvent.change(screen.getByLabelText("Given as"), { target: { value } });

    expect(screen.getByLabelText("Image")).toHaveValue("ubuntu:24.04");
    expect(promptButton()).toBeNull();

    giveAs("body");
    write("debasher::pull_docker_img img");
    fireEvent.click(promptButton()!);
    expect(prompt()).toContain("debasher::pull_docker_img img");
    fireEvent.change(screen.getByLabelText(/^What should the code do/), { target: { value: "pull it once" } });

    giveAs("data");
    expect(screen.getByLabelText("Image")).toHaveValue("ubuntu:24.04");
    expect(screen.queryByLabelText(/^Prompt, to copy/)).toBeNull();

    giveAs("body");
    expect(code().value).toBe("debasher::pull_docker_img img");
    expect(screen.queryByLabelText(/^Prompt, to copy/)).toBeNull();
    fireEvent.click(promptButton()!);
    expect(screen.getByLabelText(/^What should the code do/)).toHaveValue("");
    click("Save");

    expect(saved().additionalMethods.dockerImgsCode).toBe("debasher::pull_docker_img img");
    expect(saved().additionalMethods.dockerImgs).toEqual([]);
  });

});
