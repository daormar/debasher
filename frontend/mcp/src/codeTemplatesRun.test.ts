// @vitest-environment node
import { execFileSync } from "node:child_process";
import { describe, expect, it } from "vitest";

import { TEMPLATE_MARKER, generateCodeTemplate } from "../../src/models/codeTemplates";
import { createOption, type ProgramOption } from "../../src/models/option";
import { createProcess } from "../../src/models/process";
import { createEmptyProgram } from "../../src/storage/programStorage";

// The templates of Python and of Bash run on the arguments of a task, here,
// among the tests that have Node.js at hand.

// Returns the template of a process named work with the options.
function makeTemplate(language: "python" | "bash", options: ProgramOption[]): string {
  const process = { ...createProcess("p", "work", {}, () => "o"), language, options };
  return generateCodeTemplate({ ...createEmptyProgram("p"), processes: [process] }, process);
}

// Runs the Python template of a process with the options, given the arguments;
// returns what `printed`, an expression, is worth at its end.
function runTemplate(options: ProgramOption[], args: string[], printed: string): string {
  const template = makeTemplate("python", options);
  return execFileSync("python3", ["-c", `${template}\nprint(${printed})`, ...args], { encoding: "utf8" }).trim();
}

// What the Bash template calls of the engine, enough for these tests, which
// do not need a built engine.
const ENGINE_STUB = `
DEBASHER_OPT_NOT_FOUND="NOT_FOUND"
debasher::read_opt_value_from_func_args() {
    local label=$1
    shift
    while [ $# -gt 0 ]; do
        if [ "$1" = "\${label}" ]; then echo "$2"; return; fi
        shift
    done
    echo "\${DEBASHER_OPT_NOT_FOUND}"
}
`;

// Runs the Bash template of a process with the options, given the arguments;
// returns what `printed`, a text with variables, is worth at its end.
function runBashTemplate(options: ProgramOption[], args: string[], printed: string): string {
  const template = makeTemplate("bash", options).replace(`# ${TEMPLATE_MARKER}`, `echo "${printed}"`);
  const script = `${ENGINE_STUB}\n${template}\nwork "$@"\necho "left: \${i-}\${fanout__idx-}"`;
  return execFileSync("bash", ["-c", script, "bash", ...args], { encoding: "utf8" }).trim();
}

describe("the Python template of a process", () => {

  it("reads options labeled with reserved words, names of the template and other characters", () => {
    const labels = ["-in", "-args", "-parser", "-int", "-a.b", "-c--d", "-inf"];
    const options = labels.map(label => createOption(label, label, { dataType: "file" }));

    expect(runTemplate(
      options,
      labels.flatMap((label, i) => [label, `v${i}`]),
      "opt_in, opt_args, opt_parser, opt_int, a_b, c_d, inf",
    )).toBe("v0 v1 v2 v3 v4 v5 v6");
  });

  it("reads a flag with such a label", () => {
    const options = [createOption("f", "-is", { dataType: "None" })];
    expect(runTemplate(options, ["-is"], "opt_is")).toBe("True");
    expect(runTemplate(options, [], "opt_is")).toBe("False");
  });

  it("reads a fanout family whose labels and count source are such", () => {
    const options = [
      createOption("n", "-range", { dataType: "int", mandatory: true }),
      createOption("o", "-in-ith", { dataType: "file", countSourceOptionId: "n" }),
    ];
    expect(runTemplate(options, ["-range", "2", "-in0", "a", "-in1", "b"], "opt_in")).toBe("['a', 'b']");
  });

});

describe("the template of a process with a fanout family", () => {

  const family = (countSourceOptionId?: string) =>
    createOption("o", "-outf-ith", { direction: "output", dataType: "file", countSourceOptionId });

  it("keeps the value of an option labeled -i in Bash, and leaves no variable behind", () => {
    const options = [
      createOption("i", "-i", { dataType: "file" }),
      createOption("n", "-n", { dataType: "int", mandatory: true }),
      createOption("x", "-fanout__idx", { dataType: "file" }),
      family("n"),
    ];
    expect(runBashTemplate(
      options,
      ["-i", "in.txt", "-n", "2", "-fanout__idx", "x.txt", "-outf0", "a", "-outf1", "b"],
      "$i $fanout_idx ${outf[*]}",
    )).toBe("in.txt x.txt a b\nleft:");
  });

  it("reads the family in Bash when -i says how many options it has", () => {
    const options = [createOption("i", "-i", { dataType: "int", mandatory: true }), family("i")];
    expect(runBashTemplate(options, ["-i", "2", "-outf0", "a", "-outf1", "b"], "$i ${outf[*]}")).toBe("2 a b\nleft:");
  });

  it("counts the family apart from an option labeled as its count", () => {
    const options = [createOption("c", "-outf_count", { dataType: "file" }), family()];
    const args = ["-outf_count", "c.txt", "-outf0", "a", "-outf1", "b"];
    expect(runBashTemplate(options, args, "$outf_count ${outf[*]}")).toBe("c.txt a b\nleft:");
    expect(runTemplate(options, args, "outf_count, outf")).toBe("c.txt ['a', 'b']");
  });

});
