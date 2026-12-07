import { describe, expect, it } from "vitest";

import {
  parseAliasOptMap,
  formatAliasOptMap,
  createSeqProcess,
  definesBashFunction,
  findSeqProcessesProblem,
  applySeqProcessChanges,
  makeSeqProcessDraft,
  parseSeqProcessDraft,
  type SeqSpecTexts,
} from "./seqProcess";

describe("findSeqProcessesProblem", () => {

  it("accepts sequential processes with names of their own", () => {
    expect(findSeqProcessesProblem([createSeqProcess("a"), createSeqProcess("b")], ["worker"])).toBeNull();
  });

  it("refuses a blank name", () => {
    expect(findSeqProcessesProblem([createSeqProcess("  ")], [])).toMatch(/no name/);
  });

  it("refuses the name of a process", () => {
    expect(findSeqProcessesProblem([createSeqProcess("worker")], ["worker"])).toMatch(/and the process "worker"/);
  });

  it("refuses two sequential processes with one name", () => {
    expect(findSeqProcessesProblem([createSeqProcess("a"), createSeqProcess("a")], [])).toMatch(/Two/);
  });

  it("refuses names that differ only in case, from a process or from another sequential process", () => {
    expect(findSeqProcessesProblem([createSeqProcess("worker")], ["Worker"])).toBe(
      '"worker" and the process "Worker" have one name, whatever the case: rename one.'
    );
    expect(findSeqProcessesProblem([createSeqProcess("a"), createSeqProcess("A")], [])).toBe(
      'Two sequential processes, "a" and "A", have one name, whatever the case: rename one.'
    );
  });

  it("refuses a list of values for the time, since a step runs only once", () => {
    const withTime = (time: string) => ({ ...createSeqProcess("a"), computationalSpecs: { time } });
    expect(findSeqProcessesProblem([withTime("00:01:00,00:02:00")], [])).toBe(
      '"a" gives a list of values for its time (00:01:00,00:02:00), but a step runs only once: give it a single value.'
    );
    expect(findSeqProcessesProblem([withTime("00:01:00")], [])).toBeNull();
  });

  it("refuses an alias together with an external alias", () => {
    const both = { ...createSeqProcess("a"), additionalSpecs: { alias: "b", externalAlias: "b.py" } };
    expect(findSeqProcessesProblem([both], [])).toMatch(/only one/);
  });

});

describe("the option map of an alias as text", () => {

  it("goes to text and back", () => {
    const mappings = [{ fromLabel: "-a", toLabel: "-b" }, { fromLabel: "-c", toLabel: "-d" }];
    expect(formatAliasOptMap(mappings)).toBe("-a:-b,-c:-d");
    expect(parseAliasOptMap("-a:-b, -c:-d,")).toEqual(mappings);
  });

});

describe("the draft of a sequential process", () => {

  // Takes some of the texts of the fields; returns what saving them gives
  function parse(texts: Partial<SeqSpecTexts>) {
    const draft = makeSeqProcessDraft(createSeqProcess("step", "s1"));
    return parseSeqProcessDraft({ ...draft, texts: { ...draft.texts, ...texts } });
  }

  it("reads the text typed, the spaces around each field left out and those inside kept", () => {
    expect(parse({ cpus: " 4 ", mem: "512", time: " 00:01:00 ", externalAlias: " my dir/x.py ", aliasOptMap: "-a:-b, -c:-d," }))
      .toMatchObject({
        seqProcess: {
          computationalSpecs: { cpus: 4, mem: 512, time: "00:01:00" },
          additionalSpecs: {
            externalAlias: "my dir/x.py",
            aliasOptMap: [{ fromLabel: "-a", toLabel: "-b" }, { fromLabel: "-c", toLabel: "-d" }],
          },
        },
      });
  });

  it("refuses CPUs or memory that is not a positive whole number, rather than change it", () => {
    expect(parse({ cpus: "0.5" })).toEqual({ problem: 'CPUs of "step": "0.5" is not a positive whole number.' });
    expect(parse({ mem: "2x" })).toEqual({ problem: 'Memory of "step": "2x" is not a positive whole number.' });
    expect(parse({ cpus: "0" })).toHaveProperty("problem");
  });

  it("refuses an entry of the option map that is not a pair OLD:NEW", () => {
    expect(parse({ aliasOptMap: "-a:-b,-c" })).toEqual({
      problem: 'Option map of the alias of "step": "-c" is not a pair OLD:NEW.',
    });
    expect(parse({ aliasOptMap: "-a:" })).toHaveProperty("problem");
  });

  it("gives back the sequential process as it was when nothing was typed, a value it would refuse included", () => {
    // A value that came from a module, which the dialog would not take typed
    const step = {
      ...createSeqProcess("step", "s1"),
      computationalSpecs: { cpus: 0.5 },
      additionalSpecs: { alias: "other", aliasOptMap: [] },
    };
    expect(parseSeqProcessDraft(makeSeqProcessDraft(step))).toEqual({ seqProcess: step });
  });

});

describe("the code of a sequential process", () => {

  it("follows a rename while it is still the code it started with", () => {
    const step = createSeqProcess("step1");
    expect(applySeqProcessChanges(step, { name: "addone" }).code).toBe("addone()\n{\n    :\n}");
  });

  it("is kept on a rename once it was written", () => {
    const step = { ...createSeqProcess("step1"), code: "step1()\n{\n    echo hi\n}" };
    expect(applySeqProcessChanges(step, { name: "addone" }).code).toBe(step.code);
  });

  it("starts empty in another language", () => {
    expect(applySeqProcessChanges(createSeqProcess("step1"), { language: "python" }).code).toBe("");
  });

  it("is refused in Bash when it defines no function of the name", () => {
    const step = { ...createSeqProcess("addone"), code: "step1()\n{\n    :\n}" };
    expect(findSeqProcessesProblem([step], [])).toMatch(/does not define a function "addone"/);
  });

  it("is not checked for an alias", () => {
    const alias = { ...createSeqProcess("a"), code: "", additionalSpecs: { alias: "b" } };
    expect(findSeqProcessesProblem([alias], [])).toBeNull();
  });

  it("recognizes the forms of a Bash function, a namespaced name included", () => {
    expect(definesBashFunction("ns.step()\n{\n :\n}", "ns.step")).toBe(true);
    expect(definesBashFunction("function step {\n :\n}", "step")).toBe(true);
    expect(definesBashFunction("function step()\n{\n :\n}", "step")).toBe(true);
    expect(definesBashFunction("nsXstep()\n{\n :\n}", "ns.step")).toBe(false);
    expect(definesBashFunction("stepper()\n{\n :\n}", "step")).toBe(false);
  });

});
