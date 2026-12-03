// @vitest-environment node
import { execFileSync } from "node:child_process";
import { describe, expect, it } from "vitest";

import { generateCodeTemplate } from "../../src/models/codeTemplates";
import { createOption, type ProgramOption } from "../../src/models/option";
import { createProcess } from "../../src/models/process";
import { createEmptyProgram } from "../../src/storage/programStorage";

// The templates of Python run as the engine runs them, here, among the tests
// that have Node.js at hand.

// Runs the Python template of a process with the options, given the arguments;
// returns what `printed`, an expression, is worth at its end.
function runTemplate(options: ProgramOption[], args: string[], printed: string): string {
  const process = { ...createProcess("p", "work", {}, () => "o"), language: "python" as const, options };
  const template = generateCodeTemplate({ ...createEmptyProgram("p"), processes: [process] }, process);
  return execFileSync("python3", ["-c", `${template}\nprint(${printed})`, ...args], { encoding: "utf8" }).trim();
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
