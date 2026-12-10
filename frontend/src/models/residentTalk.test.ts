import { describe, expect, it } from "vitest";
import type { ProgramOption } from "./option";
import type { Program } from "./program";
import { parseDraftPayload, formatTranscriptEntry, listTalkCandidates } from "./residentTalk";

function option(label: string, fields: Partial<ProgramOption> = {}): ProgramOption {
  return {
    id: label,
    label,
    direction: label.startsWith("-out") ? "output" : "input",
    dataType: "string",
    channel: "none",
    mirror: false,
    description: "",
    value: "",
    commandLine: false,
    mandatory: false,
    fromProcessSpec: false,
    ...fields,
  };
}

describe("listTalkCandidates", () => {
  it("offers the external inputs and the business outputs with no connection", () => {
    const program = {
      processes: [
        {
          name: "Launch",
          options: [
            option("-requests", { channel: "fifo", fifoTag: "external" }),
            option("-outdone", { channel: "fifo" }),
            option("-outlog", { channel: "fifo" }),
            option("-limit"),
          ],
        },
        { name: "Report", options: [option("-done", { value: "[Launch;-outdone]" })] },
      ],
      edges: [{ id: "e", sourceProcessId: "L", sourceOptionId: "-outdone", targetProcessId: "R", targetOptionId: "-done" }],
    } as unknown as Program;

    const { inputs, outputs } = listTalkCandidates(program);

    expect(inputs.map(c => `${c.processName} ${c.option.label}`)).toEqual(["Launch -requests"]);
    expect(outputs.map(c => `${c.processName} ${c.option.label}`)).toEqual(["Launch -outlog"]);
  });
});

describe("listTalkCandidates against the backend", () => {
  it("offers the FIFOs that the backend lets write and read from outside", () => {
    // The case that test_resident_fifos.py checks the backend on
    const raw = Object.values(import.meta.glob<string>(
      "../../../test/api/talk_candidates_case.json",
      { query: "?raw", import: "default", eager: true },
    ))[0];
    const talkCase: {
      processes: { name: string; kind: string; mode: string; options: [string, string, string, string | null][] }[];
      edges: [string, string, string, string][];
      inputs: string[];
      outputs: string[];
    } = JSON.parse(raw);
    const program = {
      processes: talkCase.processes.map(p => ({
        name: p.name,
        nodeKind: p.kind,
        optionsHandler: { mode: p.mode },
        options: p.options.map(([label, direction, channel, fifoTag]) => option(label, {
          id: `${p.name} ${label}`,
          direction: direction as ProgramOption["direction"],
          channel: channel as ProgramOption["channel"],
          ...(fifoTag ? { fifoTag: fifoTag as ProgramOption["fifoTag"] } : {}),
        })),
      })),
      edges: talkCase.edges.map(([sp, sl, tp, tl], i) => ({
        id: `e${i}`, sourceProcessId: sp, sourceOptionId: `${sp} ${sl}`, targetProcessId: tp, targetOptionId: `${tp} ${tl}`,
      })),
    } as unknown as Program;

    const { inputs, outputs } = listTalkCandidates(program);

    expect(inputs.map(c => `${c.processName} ${c.option.label}`)).toEqual(talkCase.inputs);
    expect(outputs.map(c => `${c.processName} ${c.option.label}`)).toEqual(talkCase.outputs);
  });
});

describe("listTalkCandidates of a node with several tasks", () => {
  it("offers nothing of a node of an array or a generator, whose FIFOs differ by task", () => {
    const program = {
      processes: [
        {
          name: "Pool",
          optionsHandler: { mode: "array" },
          options: [option("-requests", { channel: "fifo", fifoTag: "external" }), option("-outlog", { channel: "fifo" })],
        },
      ],
      edges: [],
    } as unknown as Program;

    expect(listTalkCandidates(program)).toEqual({ inputs: [], outputs: [] });
  });
});

describe("parseDraftPayload", () => {
  it("parses JSON mode and keeps text mode as a string", () => {
    expect(parseDraftPayload('{"a":\n 1}', "json")).toEqual({ a: 1 });
    expect(parseDraftPayload("one", "json")).toBeUndefined();
    expect(parseDraftPayload("one", "text")).toBe("one");
  });
});

describe("formatTranscriptEntry", () => {
  const read = (envelope: { type: string; seq: number | null; payload: unknown }) =>
    formatTranscriptEntry({ kind: "read", port: "sum", read: { envelope } });

  it("shows what was written and the payload of a DATA with its sequence number", () => {
    expect(formatTranscriptEntry({ kind: "written", port: "numbers", payload: 3 })).toBe("> numbers: 3");
    expect(read({ type: "DATA", seq: 2, payload: { n: 3 } })).toBe('< sum #2: {"n":3}');
  });

  it("marks a BARRIER as the marker of a round and a CLOSE as the end of the writer", () => {
    expect(read({ type: "BARRIER", seq: null, payload: { epoch: 7, halt: true } }))
      .toBe("< sum: [round 7, halt: the marker of a round (BARRIER)]");
    expect(read({ type: "CLOSE", seq: null, payload: {} })).toMatch(/closed the channel/);
  });

  it("gives a line that is not an envelope as it was read", () => {
    expect(formatTranscriptEntry({ kind: "read", port: "sum", read: { unparsable: "oops" } }))
      .toBe("< sum: [not an envelope] oops");
  });
});
