import { describe, expect, it } from "vitest";
import type { ProgramOption } from "../models/option";
import type { ProgramProcess } from "../models/process";
import type { Program } from "../models/program";
import type { ProgramEdge } from "../models/edge";
import { makeEmptyNodeCode } from "../models/node";
import { createEmptyProgram } from "../storage/programStorage";
import {
  computeCanvasStructuralKey,
  isValidProgramConnection,
  convertProgramToReactFlowEdges,
  convertProgramToReactFlowNodes,
  deriveSupervisorWiring,
  mergeCanvasNodes,
} from "./reactFlowAdapter";
import { computeFlippedOptionIds } from "../models/optionLayout";

function option(id: string, label: string, fields: Partial<ProgramOption> = {}): ProgramOption {
  return {
    id,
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

function process(id: string, options: ProgramOption[], y = 0): ProgramProcess {
  return {
    id,
    name: id,
    description: "",
    position: { x: 0, y },
    options,
    optionsHandler: { mode: "standard" },
    language: "bash",
    code: "",
    computationalSpecs: {},
    additionalSpecs: { force: false },
    additionalMethods: {},
  };
}

function program(processes: ProgramProcess[]): Program {
  return { ...createEmptyProgram("p"), processes };
}

const counter = process("counter", [
  option("counter-self", "-self"),
  option("counter-outself", "-outself", { channel: "fifo", value: "counter_self" }),
  option("counter-outsink", "-outsink", { channel: "fifo", value: "counter_sink" }),
]);

const sink = process("sink", [option("sink-in", "-in")], 200);

describe("isValidProgramConnection", () => {
  it("accepts a self-loop from an output to an input of the same process", () => {
    expect(
      isValidProgramConnection(program([counter, sink]), {
        source: "counter",
        sourceHandle: "counter-outself",
        target: "counter",
        targetHandle: "counter-self",
      })
    ).toBe(true);
  });

  it("still refuses a connection from an input to an output of the same process", () => {
    expect(
      isValidProgramConnection(program([counter, sink]), {
        source: "counter",
        sourceHandle: "counter-self",
        target: "counter",
        targetHandle: "counter-outself",
      })
    ).toBe(false);
  });

  it("accepts a connection between two processes", () => {
    expect(
      isValidProgramConnection(program([counter, sink]), {
        source: "counter",
        sourceHandle: "counter-outsink",
        target: "sink",
        targetHandle: "sink-in",
      })
    ).toBe(true);
  });

  it("refuses a connection into a flag", () => {
    const flagged = process("flagged", [option("flagged-v", "-v", { dataType: "None" })], 200);
    expect(
      isValidProgramConnection(program([counter, flagged]), {
        source: "counter",
        sourceHandle: "counter-outsink",
        target: "flagged",
        targetHandle: "flagged-v",
      })
    ).toBe(false);
  });

  it("refuses a connection into an option whose value comes from elsewhere", () => {
    const configured = process("configured", [
      option("configured-n", "-n", { commandLine: true }),
      option("configured-c", "-c", { fromProcessSpec: true, value: "cpus" }),
    ], 200);
    for (const targetHandle of ["configured-n", "configured-c"]) {
      expect(
        isValidProgramConnection(program([counter, configured]), {
          source: "counter",
          sourceHandle: "counter-outsink",
          target: "configured",
          targetHandle,
        })
      ).toBe(false);
    }
  });

  it("refuses a self-loop from an output that is not a fifo", () => {
    const writer = process("writer", [
      option("writer-in", "-in"),
      option("writer-outf", "-outf", { dataType: "file", value: "out.txt" }),
    ]);
    expect(
      isValidProgramConnection(program([writer]), {
        source: "writer",
        sourceHandle: "writer-outf",
        target: "writer",
        targetHandle: "writer-in",
      })
    ).toBe(false);
  });

  // a -> b by file, and b -> a closes the cycle: refused by file, accepted
  // when b writes a fifo.
  function cycle(bOutChannel: "none" | "fifo") {
    const a = process("a", [option("a-in", "-in"), option("a-out", "-out", { value: "a.txt" })]);
    const b = process(
      "b",
      [option("b-in", "-in"), option("b-out", "-out", { channel: bOutChannel, value: "b_out" })],
      200
    );
    const withAToB: Program = {
      ...program([a, b]),
      edges: [
        { id: "ab", sourceProcessId: "a", sourceOptionId: "a-out", targetProcessId: "b", targetOptionId: "b-in" },
      ],
    };
    return isValidProgramConnection(withAToB, {
      source: "b",
      sourceHandle: "b-out",
      target: "a",
      targetHandle: "a-in",
    });
  }

  it("refuses a connection that closes a cycle with no fifo", () => {
    expect(cycle("none")).toBe(false);
  });

  it("accepts a connection that closes a cycle through a fifo", () => {
    expect(cycle("fifo")).toBe(true);
  });
});

describe("computeCanvasStructuralKey", () => {
  const key = computeCanvasStructuralKey(program([counter, sink]));

  it("stays the same when a process is moved", () => {
    const moved = { ...sink, position: { x: 300, y: 400 } };
    expect(computeCanvasStructuralKey(program([counter, moved]))).toBe(key);
  });

  it("changes when a process is renamed or its options handler mode is switched", () => {
    expect(computeCanvasStructuralKey(program([counter, { ...sink, name: "drain" }]))).not.toBe(key);
    const array = { ...sink, optionsHandler: { ...sink.optionsHandler, mode: "array" as const } };
    expect(computeCanvasStructuralKey(program([counter, array]))).not.toBe(key);
  });

  it("changes when an option is added, removed or relabeled", () => {
    const added = { ...sink, options: [...sink.options, option("sink-n", "-n")] };
    expect(computeCanvasStructuralKey(program([counter, added]))).not.toBe(key);
    expect(computeCanvasStructuralKey(program([counter, { ...sink, options: [] }]))).not.toBe(key);
    const relabeled = { ...sink, options: [option("sink-in", "-inf")] };
    expect(computeCanvasStructuralKey(program([counter, relabeled]))).not.toBe(key);
  });

  it("changes when an input comes to take its value from the command line", () => {
    const fromCommandLine = { ...sink, options: [option("sink-in", "-in", { commandLine: true })] };
    expect(computeCanvasStructuralKey(program([counter, fromCommandLine]))).not.toBe(key);
  });

  it("changes when a process is added or removed", () => {
    expect(computeCanvasStructuralKey(program([counter]))).not.toBe(key);
  });
});

describe("mergeCanvasNodes", () => {
  const drawn = convertProgramToReactFlowNodes(program([
    { ...counter, position: { x: 10, y: 20 } },
    sink,
  ]));
  const source = process("source", [option("source-out", "-outf")], 500);
  // The store with the counter elsewhere, the sink relabeled and a process
  // new to the canvas
  const derived = convertProgramToReactFlowNodes(program([
    { ...counter, position: { x: 900, y: 900 } },
    { ...sink, name: "drain" },
    source,
  ]));

  function positionOf(nodes: ReturnType<typeof mergeCanvasNodes>, id: string) {
    return nodes.find(node => node.id === id)?.position;
  }

  it("keeps the position that the canvas draws, and takes the rest from the store", () => {
    const merged = mergeCanvasNodes(drawn, derived, false);
    expect(positionOf(merged, "counter")).toEqual({ x: 10, y: 20 });
    expect(merged.find(node => node.id === "sink")?.data.process.name).toBe("drain");
  });

  it("places a process new to the canvas where the store says", () => {
    expect(positionOf(mergeCanvasNodes(drawn, derived, false), "source")).toEqual({ x: 0, y: 500 });
  });

  it("drops a process that the store no longer has", () => {
    const merged = mergeCanvasNodes(drawn, convertProgramToReactFlowNodes(program([counter])), false);
    expect(merged.map(node => node.id)).toEqual(["counter"]);
  });

  it("takes every position from the store after a load from the home directory", () => {
    expect(positionOf(mergeCanvasNodes(drawn, derived, true), "counter")).toEqual({ x: 900, y: 900 });
  });
});

describe("computeCanvasStructuralKey in a resident program", () => {
  const relay: ProgramProcess = {
    ...process("relay", [
      option("relay-in", "-inf"),
      option("relay-outf", "-outf", { channel: "fifo", value: "relay_out" }),
    ]),
    language: "python",
    nodeKind: "FBPProcess",
    nodeCode: makeEmptyNodeCode(),
  };

  function resident(processes: ProgramProcess[], edges: ProgramEdge[] = []): Program {
    return { ...program(processes), programType: "resident", edges };
  }

  const key = computeCanvasStructuralKey(resident([relay]));

  it("changes when a node becomes an initiator or starts to observe the outside world", () => {
    expect(computeCanvasStructuralKey(resident([{ ...relay, initiator: true }]))).not.toBe(key);
    const observing = { ...relay, nodeCode: { ...makeEmptyNodeCode(), observe: "self.poll()" } };
    expect(computeCanvasStructuralKey(resident([observing]))).not.toBe(key);
  });

  it("changes when the value of a configuration option comes from elsewhere", () => {
    const fromCommandLine = { ...relay, options: [option("relay-n", "-n", { commandLine: true }), relay.options[1]] };
    const fromSpec = { ...relay, options: [option("relay-n", "-n", { fromProcessSpec: true, value: "cpus" }), relay.options[1]] };
    expect(computeCanvasStructuralKey(resident([fromCommandLine]))).not.toBe(computeCanvasStructuralKey(resident([fromSpec])));
  });

  it("changes when an option changes its sort", () => {
    const configured = { ...relay, options: [option("relay-in", "-inf", { commandLine: true }), relay.options[1]] };
    expect(computeCanvasStructuralKey(resident([configured]))).not.toBe(key);
  });

  it("stays the same when a connection is made", () => {
    const loop: ProgramEdge = {
      id: "loop",
      sourceProcessId: "relay",
      sourceOptionId: "relay-outf",
      targetProcessId: "relay",
      targetOptionId: "relay-in",
    };
    expect(computeCanvasStructuralKey(resident([relay], [loop]))).toBe(key);
  });

  it("stays as in a general program when the program is general", () => {
    expect(computeCanvasStructuralKey(program([relay]))).not.toBe(key);
    expect(computeCanvasStructuralKey(program([{ ...relay, initiator: true }]))).toBe(computeCanvasStructuralKey(program([relay])));
  });
});

describe("convertProgramToReactFlowEdges", () => {
  function edge(id: string, source: string, sourceOption: string, target: string, targetOption: string): ProgramEdge {
    return { id, sourceProcessId: source, sourceOptionId: sourceOption, targetProcessId: target, targetOptionId: targetOption };
  }

  it("draws a self-loop next to its node, not along the lane of the back edges", () => {
    const [loop] = convertProgramToReactFlowEdges({
      ...program([counter, sink]),
      edges: [edge("loop", "counter", "counter-outself", "counter", "counter-self")],
    });
    expect(loop.type).toBe("selfloop");
    expect(loop.data).toEqual({ sourceLeftRank: 1, targetLeftRank: 0 });
  });

  it("still draws an edge back up to another process along the lane", () => {
    const up = process("up", [option("up-in", "-in"), option("up-outf", "-outf", { channel: "fifo", value: "up_out" })], 400);
    const [back] = convertProgramToReactFlowEdges({
      ...program([counter, up]),
      edges: [edge("back", "up", "up-outf", "counter", "counter-self")],
    });
    expect(back.type).toBe("backedge");
  });

  it("gives a fanout edge that goes back up the detour of a back edge", () => {
    const scatter = process("scatter", [
      option("scatter-w", "-w", { commandLine: true }),
      option("scatter-out", "-outf-ith", { countSourceOptionId: "scatter-w" }),
    ], 400);
    const worker = { ...process("worker", [option("worker-in", "-inf")]), optionsHandler: { mode: "array" as const } };
    const edges = [edge("fan", "scatter", "scatter-out", "worker", "worker-in")];
    const [up] = convertProgramToReactFlowEdges({ ...program([scatter, worker]), edges });
    expect(up.type).toBe("fanout");
    expect(up.data).toMatchObject({ narrowEnd: "source", detourX: 260 });
    const [down] = convertProgramToReactFlowEdges({ ...program([{ ...scatter, position: { x: 0, y: 0 } }, { ...worker, position: { x: 0, y: 400 } }]), edges });
    expect(down.type).toBe("fanout");
    expect(down.data).not.toHaveProperty("detourX");
  });

  it("sets apart the self-loops of a node by the place of their handles", () => {
    const twice = process("twice", [
      option("twice-a", "-a"),
      option("twice-b", "-b"),
      option("twice-outa", "-outa", { channel: "fifo", value: "twice_a" }),
      option("twice-outb", "-outb", { channel: "fifo", value: "twice_b" }),
    ]);
    const [outer, inner] = convertProgramToReactFlowEdges({
      ...program([twice]),
      edges: [
        edge("outer", "twice", "twice-outa", "twice", "twice-a"),
        edge("inner", "twice", "twice-outb", "twice", "twice-b"),
      ],
    });
    expect(outer.data).toEqual({ sourceLeftRank: 1, targetLeftRank: 1 });
    expect(inner.data).toEqual({ sourceLeftRank: 0, targetLeftRank: 0 });
  });
});

describe("convertProgramToReactFlowEdges with label edges", () => {
  function edge(id: string, source: string, sourceOption: string, target: string, targetOption: string): ProgramEdge {
    return {
      id,
      sourceProcessId: source,
      sourceOptionId: sourceOption,
      targetProcessId: target,
      targetOptionId: targetOption,
      display: "label",
    };
  }

  const left = process("left", [option("left-in", "-in")], 400);
  const right = process("right", [option("right-in", "-in"), option("right-inb", "-inb")], 400);
  const other = process("other", [option("other-out", "-out")]);

  it("draws a label edge whatever route a line would take, a self-loop included", () => {
    const [loop] = convertProgramToReactFlowEdges({
      ...program([counter, sink]),
      edges: [edge("loop", "counter", "counter-outself", "counter", "counter-self")],
    });
    expect(loop.type).toBe("label");
    expect(loop.data).toMatchObject({ sourceText: "counter -outself", isFifo: true });
  });

  it("names every target of an output in one source stub, drawn by its first label edge", () => {
    const edges = convertProgramToReactFlowEdges({
      ...program([counter, left, right]),
      edges: [
        edge("toLeft", "counter", "counter-outsink", "left", "left-in"),
        { ...edge("line", "counter", "counter-outsink", "right", "right-inb"), display: "line" },
        edge("toRight", "counter", "counter-outsink", "right", "right-in"),
      ],
    });
    expect(edges.map(e => e.type)).toEqual(["label", undefined, "label"]);
    expect(edges[0].data).toMatchObject({
      sourceKey: "counter:counter-outsink",
      sourceStub: { targetTexts: ["left -in", "right -in"], targetProcessIds: ["left", "right"] },
    });
    expect(edges[2].data).not.toHaveProperty("sourceStub");
  });

  it("sets apart the label edges into one input", () => {
    const edges = convertProgramToReactFlowEdges({
      ...program([counter, other, left]),
      edges: [
        edge("first", "counter", "counter-outsink", "left", "left-in"),
        edge("second", "other", "other-out", "left", "left-in"),
      ],
    });
    expect(edges.map(e => [e.data?.targetIndex, e.data?.targetCount])).toEqual([[0, 2], [1, 2]]);
    expect(edges[1].data).toMatchObject({ sourceText: "other -out", isFifo: false });
  });
});

describe("deriveSupervisorWiring", () => {
  function residentNode(id: string, fields: Partial<ProgramProcess> = {}, y = 0): ProgramProcess {
    return { ...process(id, [], y), language: "python", nodeKind: "FBPProcess", nodeCode: makeEmptyNodeCode(), ...fields };
  }

  const sup = residentNode("sup", { nodeKind: "Supervisor", nodeCode: undefined }, 300);
  const first = residentNode("first", { initiator: true });
  const second = residentNode("second", { optionsHandler: { mode: "array" } }, 150);

  function resident(processes: ProgramProcess[]): Program {
    return { ...program(processes), programType: "resident" };
  }

  it("draws nothing in a program without a Supervisor, nor in a general one", () => {
    expect(deriveSupervisorWiring(resident([first, second]))).toEqual({ handles: {}, edges: [] });
    expect(deriveSupervisorWiring(program([first, second, sup]))).toEqual({ handles: {}, edges: [] });
  });

  it("gives every node a heartbeat channel and every initiator a control port", () => {
    const { handles } = deriveSupervisorWiring(resident([first, second, sup]));
    expect(handles.first.map(h => h.kind)).toEqual(["heartbeat", "trigger"]);
    expect(handles.second.map(h => h.kind)).toEqual(["heartbeat"]);
    expect(handles.sup.map(h => `${h.row}:${h.label} ${h.tag}`)).toEqual([
      "top:first heartbeat",
      "top:second heartbeat",
      "top:manual trigger",
      "bottom:first initiator",
    ]);
  });

  it("draws the edges read only, one fanout edge for a node of several tasks", () => {
    const { edges } = deriveSupervisorWiring(resident([first, second, sup]));
    expect(edges.map(e => `${e.source}->${e.target}`)).toEqual(["first->sup", "sup->first", "second->sup"]);
    expect(edges.every(e => e.selectable === false && e.deletable === false)).toBe(true);
    const fromArray = edges.find(e => e.source === "second")!;
    expect(fromArray.type).toBe("fanout");
    expect(fromArray.data).toMatchObject({ narrowEnd: "target" });
  });

  it("has the topology that script generation gives the same program", () => {
    // The case that test_resident_generation.py checks script generation on
    const raw = Object.values(import.meta.glob<string>(
      "../../../test/api/supervisor_wiring_case.json",
      { query: "?raw", import: "default", eager: true },
    ))[0];
    const wiringCase: {
      processes: { name: string; kind: string; mode: "standard" | "array" | "generator"; initiator: boolean }[];
      wiring: [string, string, string, boolean][];
    } = JSON.parse(raw);
    const processes = wiringCase.processes.map((p, index) => residentNode(p.name, {
      nodeKind: p.kind as ProgramProcess["nodeKind"],
      optionsHandler: { mode: p.mode },
      initiator: p.initiator,
    }, index * 100));

    const { edges } = deriveSupervisorWiring(resident(processes));

    const wiring = edges.map(e => [
      e.source, e.target, e.id.startsWith("wiring:hb:") ? "heartbeat" : "initiator", e.type === "fanout",
    ]);
    expect(wiring.map(w => JSON.stringify(w)).sort()).toEqual(wiringCase.wiring.map(w => JSON.stringify(w)).sort());
  });

  it("sends to the tasks of an initiator of several tasks as a fanout family", () => {
    const arrayInitiator = { ...second, initiator: true };
    const { edges } = deriveSupervisorWiring(resident([arrayInitiator, sup]));
    const trigger = edges.find(e => e.source === "sup")!;
    expect(trigger.type).toBe("fanout");
    expect(trigger.data).toMatchObject({ narrowEnd: "source" });
  });

  it("gives the canvas nodes their handles only while the wiring is shown", () => {
    const withWiring = resident([first, second, sup]);
    expect(convertProgramToReactFlowNodes(withWiring).every(n => n.data.wiringHandles.length === 0)).toBe(true);
    expect(convertProgramToReactFlowNodes(withWiring, true).find(n => n.id === "sup")!.data.wiringHandles).toHaveLength(4);
    expect(computeCanvasStructuralKey(withWiring, true)).not.toBe(computeCanvasStructuralKey(withWiring));
    expect(computeCanvasStructuralKey(program([first]), true)).toBe(computeCanvasStructuralKey(program([first])));
  });
});

describe("computeFlippedOptionIds", () => {
  it("flips no handle of a self-loop", () => {
    const withLoop: Program = {
      ...program([counter, sink]),
      edges: [
        {
          id: "loop",
          sourceProcessId: "counter",
          sourceOptionId: "counter-outself",
          targetProcessId: "counter",
          targetOptionId: "counter-self",
        },
      ],
    };
    expect(computeFlippedOptionIds(withLoop).size).toBe(0);
  });
});

describe("isValidProgramConnection in a resident program", () => {

  function node(id: string, options: ProgramOption[], y = 0): ProgramProcess {
    return { ...process(id, options, y), language: "python", nodeKind: "FBPProcess" };
  }

  const relay = node("relay", [
    option("relay-in", "-inf"),
    option("relay-ext", "-ext", { channel: "fifo", fifoTag: "external", value: "relay_ext" }),
    option("relay-n", "-n", { commandLine: true }),
    option("relay-v", "-v", { dataType: "None" }),
    option("relay-outf", "-outf", { channel: "fifo", value: "relay_out" }),
    option("relay-outv", "-outv", { value: "/tmp/v" }),
  ]);

  const collect = node("collect", [option("collect-in", "-inf")], 200);

  function resident(processes: ProgramProcess[]): Program {
    return { ...program(processes), programType: "resident" };
  }

  function connects(sourceHandle: string, target: string, targetHandle: string, source = "relay") {
    return isValidProgramConnection(resident([relay, collect]), {
      source,
      target,
      sourceHandle,
      targetHandle,
    });
  }

  it("joins a business output to an input of another node or of the same one", () => {
    expect(connects("relay-outf", "collect", "collect-in")).toBe(true);
    expect(connects("relay-outf", "relay", "relay-in")).toBe(true);
  });

  it("joins nothing from an output that is not a FIFO", () => {
    expect(connects("relay-outv", "collect", "collect-in")).toBe(false);
  });

  it("joins nothing into an external input or a configuration option", () => {
    expect(connects("relay-outf", "relay", "relay-ext")).toBe(false);
    expect(connects("relay-outf", "relay", "relay-n")).toBe(false);
    expect(connects("relay-outf", "relay", "relay-v")).toBe(false);
  });

  it("keeps a single connection into each business input", () => {
    const withEdge: Program = {
      ...resident([relay, collect]),
      edges: [{
        id: "e1",
        sourceProcessId: "relay",
        sourceOptionId: "relay-outf",
        targetProcessId: "collect",
        targetOptionId: "collect-in",
      }],
    };
    expect(isValidProgramConnection(withEdge, {
      source: "relay",
      target: "collect",
      sourceHandle: "relay-outf",
      targetHandle: "collect-in",
    })).toBe(false);
  });

  it("leaves a general program as it was", () => {
    expect(isValidProgramConnection(program([relay, collect]), {
      source: "relay",
      target: "collect",
      sourceHandle: "relay-outv",
      targetHandle: "collect-in",
    })).toBe(true);
  });

});
