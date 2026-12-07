import type {
  Connection,
  Edge,
  Node,
} from "@xyflow/react";

import type { Program } from "../models/program";
import type { ProgramProcess } from "../models/process";
import type { ProgramEdge } from "../models/edge";
import { edgeEndText, findEdgeEnds, isLabelEdge } from "../models/edge";
import type { Position } from "../models/position";
import type { ProgramOption } from "../models/option";
import { getOptionValueSource } from "../models/option";
import { isFanoutEndpoint, isFanoutPartnerMode, isValidEdge } from "../models/connections";
import { computeFlippedOptionIds } from "../models/optionLayout";
import {
  configurationSource,
  nodeOptionRole,
  observesOutside,
} from "../models/node";

/**
 * Data stored inside every React Flow node.
 */
export interface ProgramProcessData {
  process: ProgramProcess;
  flippedOptionIds: Set<string>;
  // The handles of the Supervisor wiring on this canvas node, while the
  // wiring is shown (see deriveSupervisorWiring).
  wiringHandles: WiringHandle[];
  [key: string]: unknown;
}

/**
 * Takes a program and whether the Supervisor wiring is shown; returns a
 * canvas node for each process, with the handles of the wiring when it is.
 */
export function convertProgramToReactFlowNodes(
  program: Program,
  showWiring = false
): Node<ProgramProcessData>[] {

  const flippedOptionIds = computeFlippedOptionIds(program);

  const wiringHandles = showWiring ? deriveSupervisorWiring(program).handles : {};

  return program.processes.map(process => ({

    id: process.id,

    type: "program",

    position: process.position,

    data: {
      process,
      flippedOptionIds,
      wiringHandles: wiringHandles[process.id] ?? [],
    },

  }));

}

// Takes the canvas nodes that the canvas draws, those derived again from the
// store, and whether the program was just loaded again from its home
// directory; returns the canvas nodes to draw: each one derived from the
// store, at the position that the canvas already draws it, ahead of the store
// while a process is dragged. A process new to the list, and every process
// after a load from the home directory, whose positions someone else saved,
// takes the position of the store.
export function mergeCanvasNodes(
  current: Node<ProgramProcessData>[],
  nodes: Node<ProgramProcessData>[],
  fromDisk: boolean
): Node<ProgramProcessData>[] {
  if (fromDisk) {
    return nodes;
  }
  const currentById = new Map(current.map(node => [node.id, node]));
  return nodes.map(node => {
    const existing = currentById.get(node.id);
    return existing ? { ...node, position: existing.position } : node;
  });
}

// The color of the edges of the Supervisor wiring, which are drawn dotted,
// apart from the business channels, dashed as every edge from a FIFO.
export const WIRING_EDGE_COLOR = "#7f93b5";

/**
 * A handle of the Supervisor wiring: on a node, its heartbeat channel (an
 * output) or, on an initiator, its control port (an input); on the
 * Supervisor, the other end of each of them, named after its node (for a
 * control port, an initiator port), and its manual trigger port, written
 * from outside the program. None of them is
 * an option of the program model, and none accepts a connection.
 */
export interface WiringHandle {
  id: string;
  row: "top" | "bottom";
  type: "source" | "target";
  label: string;
  // On the Supervisor, where a heartbeat channel and an initiator port of the
  // same node both carry its name, which channel the handle is, shown small
  // after the label.
  tag?: "heartbeat" | "initiator" | "trigger";
  // "trigger" for both ends of a channel that carries triggers, drawn alike
  kind: "heartbeat" | "trigger" | "manual";
}

/**
 * Takes a program; returns the Supervisor wiring that the canvas draws, the
 * handles of each canvas node and the edges between them, read only, or
 * none for a program without a Supervisor. The rule is the one of script
 * generation (see api/resident_supervisor_wiring.py): the Supervisor, the
 * nodes and which of them are initiators, and whether a node runs as
 * several tasks, whose channels the Supervisor then reads or writes as a
 * fanout family.
 */
export function deriveSupervisorWiring(
  program: Program
): { handles: Record<string, WiringHandle[]>; edges: Edge[] } {

  const supervisor = program.processes.find(process => process.nodeKind === "Supervisor");

  if (program.programType !== "resident" || !supervisor) {
    return { handles: {}, edges: [] };
  }

  const nodes = program.processes.filter(process => process !== supervisor);

  const supervisorInputs: WiringHandle[] = [];
  const supervisorOutputs: WiringHandle[] = [];
  const handles: Record<string, WiringHandle[]> = {};
  const edges: Edge[] = [];

  const maxProcessX = Math.max(...program.processes.map(process => process.position.x));

  function makeWiringEdge(id: string, source: ProgramProcess, sourceHandle: string, target: ProgramProcess, targetHandle: string, familyEnd: "source" | "target"): Edge {
    const isFanout = isFanoutPartnerMode(familyEnd === "source" ? target : source);
    const detour = isBackEdge(source, target)
      ? { detourX: maxProcessX + BACK_EDGE_MARGIN, sourceLeftRank: 0, targetLeftRank: 0 }
      : undefined;
    return {
      id,
      source: source.id,
      sourceHandle,
      target: target.id,
      targetHandle,
      selectable: false,
      deletable: false,
      focusable: false,
      ...(isFanout
        ? { type: "fanout", data: { narrowEnd: familyEnd, isFifo: true, wiring: true, ...detour } }
        : detour
        ? { type: "backedge", data: detour }
        : {}),
      style: { stroke: WIRING_EDGE_COLOR, strokeDasharray: "2 4" },
    };
  }

  for (const node of nodes) {

    const nodeHandles: WiringHandle[] = [
      { id: "wiring:hb", row: "bottom", type: "source", label: "heartbeat", kind: "heartbeat" },
    ];

    supervisorInputs.push(
      { id: `wiring:hb:${node.id}`, row: "top", type: "target", label: node.name, tag: "heartbeat", kind: "heartbeat" }
    );

    edges.push(makeWiringEdge(`wiring:hb:${node.id}`, node, "wiring:hb", supervisor, `wiring:hb:${node.id}`, "target"));

    if (node.initiator) {

      nodeHandles.push(
        { id: "wiring:trigger", row: "top", type: "target", label: "control", kind: "trigger" }
      );

      supervisorOutputs.push(
        { id: `wiring:trigger:${node.id}`, row: "bottom", type: "source", label: node.name, tag: "initiator", kind: "trigger" }
      );

      edges.push(makeWiringEdge(`wiring:trigger:${node.id}`, supervisor, `wiring:trigger:${node.id}`, node, "wiring:trigger", "source"));

    }

    handles[node.id] = nodeHandles;

  }

  handles[supervisor.id] = [
    ...supervisorInputs,
    { id: "wiring:manual", row: "top", type: "target", label: "manual", tag: "trigger", kind: "manual" },
    ...supervisorOutputs,
  ];

  return { handles, edges };

}

// Takes an option of a general program; returns, for an input, where its
// value comes from when no connection can give it (what its hollow handle
// and its tag show), and an empty text otherwise.
function getGeneralOptionKey(option: ProgramOption): string {
  return option.direction === "input" ? getOptionValueSource(option) ?? "" : "";
}

// Takes an option of a node of a resident program; returns its sort and, for
// a configuration option, where its value comes from (what its handle and
// its tag show).
function getResidentOptionKey(option: ProgramOption): string {
  const role = nodeOptionRole(option);
  return role === "configuration" ? `${role}:${configurationSource(option)}` : role;
}

/**
 * Takes a program and whether the Supervisor wiring is shown; returns the
 * structural key of the program: for each process, its id, name and options
 * handler mode, and the id, label and direction of each option with where
 * the value of an input comes from. The canvas refreshes its canvas nodes
 * when the key changes (see ProgramCanvas), which makes the canvas library
 * measure their handles again, so whatever changes the handles of a canvas
 * node has to be part of it; moving a process leaves it as it is.
 */
export function computeCanvasStructuralKey(program: Program, showWiring = false): string {
  // A resident program adds what decides how the handles of a node are
  // drawn: its node kind, whether it is an initiator or observes the outside
  // world, the sort of each option, and whether the wiring is shown, which
  // adds and removes handles
  const isResident = program.programType === "resident";
  const wiring = isResident && showWiring ? "|wiring" : "";
  return program.processes
    .map(process => {
      const options = process.options
        .map(o => `${o.id}:${o.label}:${o.direction}:${isResident ? getResidentOptionKey(o) : getGeneralOptionKey(o)}`)
        .join(",");
      const key = `${process.id}:${process.name}:${process.optionsHandler.mode}:${options}`;
      return isResident
        ? `${key}:${process.nodeKind}:${!!process.initiator}:${observesOutside(process)}`
        : key;
    })
    .join("|") + wiring;
}

// Horizontal clearance (px) between the detour lane a back edge (see
// isBackEdge) is routed through and the rightmost process in the
// program, so the lane sits clear of every node's box. Unlike a
// process's left edge (its bare position.x), its right edge isn't in
// the Program model at all (ProcessNode has no fixed width, only a
// minWidth, and grows with however many options it has) so this
// margin has to double as a stand-in for "widest plausible node width"
// too. Comfortable for the option counts in data/programs today; a
// process with an unusually large number of options could in
// principle still poke past it.
const BACK_EDGE_MARGIN = 260;

/**
 * Takes the source and the target processes of an edge; returns true when
 * the edge goes back up, its target at or above its source, which a cycle
 * always has. Such an edge is drawn by BackEdge, along the detour lane.
 */
function isBackEdge(
  sourceProcess: ProgramProcess | undefined,
  targetProcess: ProgramProcess | undefined
): boolean {
  return (
    !!sourceProcess &&
    !!targetProcess &&
    targetProcess.position.y <= sourceProcess.position.y
  );
}

/**
 * What the adapter gives a label edge (see LabelEdge). The stub at the
 * target names the source. The stub at the source is drawn by only one of
 * the label edges of its output, the first in the program, and names the
 * targets of all of them, so that an output with several label edges shows
 * one stub rather than several on top of each other. An input with several
 * label edges, one per source, shows one stub per edge, side by side.
 */
export interface LabelEdgeData {
  // The output of the source, `<process id>:<option id>`, shared by every
  // label edge from it.
  sourceKey: string;
  // "<process> <option>" of the source, which the target stub shows.
  sourceText: string;
  // Only on the edge that draws the source stub.
  sourceStub?: LabelEdgeSourceStub;
  // The place of this edge among the label edges into the same input.
  targetIndex: number;
  targetCount: number;
  isFifo: boolean;
  [key: string]: unknown;
}

export interface LabelEdgeSourceStub {
  // "<process> <option>" of each target, in program order.
  targetTexts: string[];
  targetProcessIds: string[];
}

// Takes a process and one of its options, either maybe missing; returns the
// text by which a label edge names the option (see edgeEndText).
function formatOptionText(process: ProgramProcess | undefined, option: ProgramOption | undefined): string {
  return edgeEndText(process?.name ?? "?", option?.label ?? "?");
}

// Takes a program; returns what the adapter gives each of its label edges,
// by edge id.
function buildLabelEdgeData(program: Program): Map<string, LabelEdgeData> {

  const processById = new Map(program.processes.map(process => [process.id, process]));

  const findOption = (processId: string, optionId: string) =>
    processById.get(processId)?.options.find(option => option.id === optionId);

  const labelEdges = program.edges.filter(isLabelEdge);

  const bySource = new Map<string, ProgramEdge[]>();
  const byTarget = new Map<string, ProgramEdge[]>();

  for (const edge of labelEdges) {
    const sourceKey = `${edge.sourceProcessId}:${edge.sourceOptionId}`;
    const targetKey = `${edge.targetProcessId}:${edge.targetOptionId}`;
    bySource.set(sourceKey, [...(bySource.get(sourceKey) ?? []), edge]);
    byTarget.set(targetKey, [...(byTarget.get(targetKey) ?? []), edge]);
  }

  const data = new Map<string, LabelEdgeData>();

  for (const edge of labelEdges) {

    const sourceKey = `${edge.sourceProcessId}:${edge.sourceOptionId}`;
    const siblings = bySource.get(sourceKey)!;
    const intoTarget = byTarget.get(`${edge.targetProcessId}:${edge.targetOptionId}`)!;
    const sourceOption = findOption(edge.sourceProcessId, edge.sourceOptionId);

    data.set(edge.id, {
      sourceKey,
      sourceText: formatOptionText(processById.get(edge.sourceProcessId), sourceOption),
      ...(siblings[0] === edge
        ? {
            sourceStub: {
              targetTexts: siblings.map(sibling =>
                formatOptionText(
                  processById.get(sibling.targetProcessId),
                  findOption(sibling.targetProcessId, sibling.targetOptionId)
                )
              ),
              targetProcessIds: siblings.map(sibling => sibling.targetProcessId),
            },
          }
        : {}),
      targetIndex: intoTarget.indexOf(edge),
      targetCount: intoTarget.length,
      isFifo: sourceOption?.channel === "fifo",
    });

  }

  return data;

}

/**
 * Takes a program; returns a canvas edge for each of its edges, with the way
 * it is drawn: a label edge, a fanout edge, a self-loop, a back edge, or a
 * plain edge.
 */
export function convertProgramToReactFlowEdges(
  program: Program
): Edge[] {

  const labelData = buildLabelEdgeData(program);

  // Computed once per call (not per edge): every back edge shares the
  // same detour lane, positioned clear of every process in the
  // program regardless of which ones actually sit between a given
  // back edge's source and target.
  const maxProcessX = program.processes.length
    ? Math.max(...program.processes.map(process => process.position.x))
    : 0;

  const flippedOptionIds = computeFlippedOptionIds(program);

  return program.edges.map(edge => {

    // A label edge draws no route, so none of what follows applies to it.
    const label = labelData.get(edge.id);

    if (label) {
      return {
        id: edge.id,
        source: edge.sourceProcessId,
        sourceHandle: edge.sourceOptionId,
        target: edge.targetProcessId,
        targetHandle: edge.targetOptionId,
        type: "label",
        data: label,
      };
    }

    const { sourceProcess, sourceOption, targetProcess, targetOption } = findEdgeEnds(program, edge);

    const sourceIsFanout = isFanoutEndpoint(sourceProcess, sourceOption);
    const targetIsFanout = isFanoutEndpoint(targetProcess, targetOption);
    const isFanoutEdge = sourceIsFanout || targetIsFanout;

    // A flipped mutual-FIFO return edge (see computeFlippedOptionIds)
    // already has its handles facing each other, so it never needs
    // BackEdge's rectilinear detour even though its target still sits
    // at or above its source.
    const isFlippedReturnEdge =
      flippedOptionIds.has(edge.sourceOptionId) &&
      flippedOptionIds.has(edge.targetOptionId);

    // A self-loop is drawn next to its own node (see SelfLoopEdge), not
    // along the lane of the back edges, which joins processes far apart.
    const selfLoop = !isFanoutEdge && edge.sourceProcessId === edge.targetProcessId;

    // Whether the edge goes back up and takes the detour lane, whatever it
    // looks like: a fanout edge that goes back up draws its wedge along
    // the detour too (see FanoutEdge).
    const goesBack =
      !selfLoop && !isFlippedReturnEdge && isBackEdge(sourceProcess, targetProcess);

    const backEdge = !isFanoutEdge && goesBack;

    // How many output ports sit to the right of the source port on its
    // node (0 for the rightmost). BackEdge and SelfLoopEdge use this to
    // lift an edge's near-node detour higher the further left its source
    // port sits, so edges from different output ports on the same node
    // fan out at different heights instead of overlapping.
    const sourceOutputOptions = sourceProcess?.options.filter(
      option => option.direction === "output"
    ) ?? [];

    const sourceOptionIndex = sourceOutputOptions.findIndex(
      option => option.id === edge.sourceOptionId
    );

    const sourceLeftRank = sourceOptionIndex === -1
      ? 0
      : sourceOutputOptions.length - 1 - sourceOptionIndex;

    // Same idea, on the receiving end: how many input ports sit to the
    // right of the target port on its node. BackEdge uses this to raise
    // the target-side rise the further left the target port sits.
    const targetInputOptions = targetProcess?.options.filter(
      option => option.direction === "input"
    ) ?? [];

    const targetOptionIndex = targetInputOptions.findIndex(
      option => option.id === edge.targetOptionId
    );

    const targetLeftRank = targetOptionIndex === -1
      ? 0
      : targetInputOptions.length - 1 - targetOptionIndex;

    return {

      id: edge.id,

      source: edge.sourceProcessId,

      sourceHandle: edge.sourceOptionId,

      target: edge.targetProcessId,

      targetHandle: edge.targetOptionId,

      // Omitted (rather than set to undefined) for a plain edge, so
      // ReactFlow's `{...defaultEdgeOptions, ...edge}` merge doesn't have
      // an explicit `type: undefined` here clobbering the default type
      // ProgramCanvas configures (see its defaultEdgeOptions).
      ...(isFanoutEdge
        ? { type: "fanout" }
        : selfLoop
        ? { type: "selfloop" }
        : backEdge
        ? { type: "backedge" }
        : {}),

      data: isFanoutEdge
        ? {
            narrowEnd: sourceIsFanout ? "source" : "target",
            isFifo: sourceOption?.channel === "fifo",
            ...(goesBack ? { detourX: maxProcessX + BACK_EDGE_MARGIN, sourceLeftRank, targetLeftRank } : {}),
          }
        : selfLoop
        ? { sourceLeftRank, targetLeftRank }
        : backEdge
        ? { detourX: maxProcessX + BACK_EDGE_MARGIN, sourceLeftRank, targetLeftRank }
        : undefined,

      style: sourceOption?.channel === "fifo"
        ? { strokeDasharray: "6 4" }
        : undefined,

    };

  });

}

// Takes a program and a connection drawn on the canvas; returns true when
// the rules of the connections allow it (see isValidEdge).
export function isValidProgramConnection(
  program: Program,
  connection: Connection | Edge
): boolean {

  const { source, target, sourceHandle, targetHandle } = connection;

  return (
    !!source &&
    !!target &&
    !!sourceHandle &&
    !!targetHandle &&
    isValidEdge(program, {
      sourceProcessId: source,
      sourceOptionId: sourceHandle,
      targetProcessId: target,
      targetOptionId: targetHandle,
    })
  );

}

// Takes a connection drawn on the canvas; returns the edge of the program
// model for it, with a new id, or null when one of its ends is missing.
export function convertConnectionToProgramEdge(
  connection: Connection
): ProgramEdge | null {

  if (
    !connection.source ||
    !connection.target ||
    !connection.sourceHandle ||
    !connection.targetHandle
  ) {
    return null;
  }

  return {

    id: crypto.randomUUID(),

    sourceProcessId: connection.source,

    sourceOptionId: connection.sourceHandle,

    targetProcessId: connection.target,

    targetOptionId: connection.targetHandle,

  };

}

// Takes a canvas node; returns its position.
export function getNodePosition(
  node: Node
): Position {

  return {

    x: node.position.x,

    y: node.position.y,

  };

}
