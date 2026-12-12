import type {
  Connection,
  Edge,
  Node,
} from "@xyflow/react";

import type { Program } from "../models/program";
import type { ProgramProcess } from "../models/process";
import type { ProgramEdge } from "../models/edge";
import { edgeEndText, findEdgeEnds, getEdgeSourceKey, getEdgeTargetKey, isLabelEdge } from "../models/edge";
import type { Position } from "../models/position";
import type { ProgramOption } from "../models/option";
import { getOptionValueSource } from "../models/option";
import { isFanoutEndpoint, isFanoutPartnerMode, isValidEdge } from "../models/connections";
import { computeFlippedOptionIds } from "../models/optionLayout";
import {
  getConfigurationSource,
  getPotentialNodeOptionRole,
  observesOutside,
} from "../models/node";
import type { NodeKind } from "../models/node";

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

  const backEdgeLaneX = Math.max(...program.processes.map(process => process.position.x)) + BACK_EDGE_MARGIN;

  // A heartbeat channel from every node, and an initiator port to every
  // initiator
  const heartbeats = nodes.map(node => makeHeartbeatChannel(node, supervisor, backEdgeLaneX));
  const initiatorPorts = nodes
    .filter(node => node.initiator)
    .map(node => makeInitiatorPort(node, supervisor, backEdgeLaneX));
  const channels = [...heartbeats, ...initiatorPorts];

  // Each node has its end of each of its channels, the heartbeat first
  const handles: Record<string, WiringHandle[]> = {};
  for (const channel of channels) {
    handles[channel.node.id] = [...(handles[channel.node.id] ?? []), channel.nodeHandle];
  }

  // The Supervisor has the inputs that face the nodes, then the manual
  // trigger port, written from outside the program, then the outputs that
  // face the initiators
  handles[supervisor.id] = [
    ...heartbeats.map(channel => channel.supervisorHandle),
    { id: "wiring:manual", row: "top", type: "target", label: "manual", tag: "trigger", kind: "manual" },
    ...initiatorPorts.map(channel => channel.supervisorHandle),
  ];

  // The edges node by node
  const edges = nodes.flatMap(node =>
    channels.filter(channel => channel.node === node).map(channel => channel.edge)
  );

  return { handles, edges };

}

// A channel of the Supervisor wiring between a node and the Supervisor: the
// node, its handle, the handle of the Supervisor and the edge between them.
interface WiringChannel {
  node: ProgramProcess;
  nodeHandle: WiringHandle;
  supervisorHandle: WiringHandle;
  edge: Edge;
}

// Takes a node, the Supervisor and the x of the lane of the back edges;
// returns the heartbeat channel of the node, which the Supervisor reads.
function makeHeartbeatChannel(node: ProgramProcess, supervisor: ProgramProcess, backEdgeLaneX: number): WiringChannel {
  const supervisorHandleId = `wiring:hb:${node.id}`;
  return {
    node,
    nodeHandle: { id: "wiring:hb", row: "bottom", type: "source", label: "heartbeat", kind: "heartbeat" },
    supervisorHandle: {
      id: supervisorHandleId, row: "top", type: "target", label: node.name, tag: "heartbeat", kind: "heartbeat",
    },
    edge: makeWiringEdge(supervisorHandleId, node, "wiring:hb", supervisor, supervisorHandleId, "target", backEdgeLaneX),
  };
}

// Takes an initiator, the Supervisor and the x of the lane of the back
// edges; returns the initiator port of the Supervisor, which the control
// port of the initiator reads.
function makeInitiatorPort(node: ProgramProcess, supervisor: ProgramProcess, backEdgeLaneX: number): WiringChannel {
  const supervisorHandleId = `wiring:trigger:${node.id}`;
  return {
    node,
    nodeHandle: { id: "wiring:trigger", row: "top", type: "target", label: "control", kind: "trigger" },
    supervisorHandle: {
      id: supervisorHandleId, row: "bottom", type: "source", label: node.name, tag: "initiator", kind: "trigger",
    },
    edge: makeWiringEdge(supervisorHandleId, supervisor, supervisorHandleId, node, "wiring:trigger", "source", backEdgeLaneX),
  };
}

// The detour of an edge that goes back up, in the lane of the back edges.
interface WiringDetour {
  detourX: number;
  sourceLeftRank: number;
  targetLeftRank: number;
}

// Takes whether an edge of the wiring joins a fanout family, the end that
// the Supervisor holds and the detour of an edge that goes back up, if it
// does; returns the type and data of the edge: a fanout edge, a back edge,
// or none for a plain one.
function getWiringEdgeShape(
  isFanout: boolean,
  familyEnd: "source" | "target",
  detour: WiringDetour | undefined,
): Partial<Edge> {
  if (isFanout) {
    return { type: "fanout", data: { narrowEnd: familyEnd, isFifo: true, wiring: true, ...detour } };
  }
  return detour ? { type: "backedge", data: { ...detour } } : {};
}

// Takes the id of an edge of the wiring, its source and target with their
// handles, the end that the Supervisor holds (where a fanout family is
// narrow) and the x of the lane of the back edges; returns the edge, read
// only and dotted.
function makeWiringEdge(
  id: string,
  source: ProgramProcess,
  sourceHandle: string,
  target: ProgramProcess,
  targetHandle: string,
  familyEnd: "source" | "target",
  backEdgeLaneX: number
): Edge {
  // Into or out of a node of several tasks, the Supervisor reads or writes a
  // fanout family, one option for each task: a fanout edge
  const isFanout = isFanoutPartnerMode(familyEnd === "source" ? target : source);
  // An edge that goes back up takes the lane of the back edges, right of
  // every process
  const detour = isBackEdge(source, target)
    ? { detourX: backEdgeLaneX, sourceLeftRank: 0, targetLeftRank: 0 }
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
    ...getWiringEdgeShape(isFanout, familyEnd, detour),
    style: { stroke: WIRING_EDGE_COLOR, strokeDasharray: "2 4" },
  };
}

// Takes an option of a general program; returns, for an input, where its
// value comes from when no connection can give it (what its hollow handle
// and its tag show), and an empty text otherwise.
function getGeneralOptionKey(option: ProgramOption): string {
  return option.direction === "input" ? getOptionValueSource(option) ?? "" : "";
}

// Takes an option of a node of a resident program and the node kind; returns
// its sort and, for a configuration option, where its value comes from (what
// its handle and its tag show).
function getResidentOptionKey(option: ProgramOption, kind: NodeKind | null | undefined): string {
  const role = getPotentialNodeOptionRole(option, kind);
  return role === "configuration" ? `${role}:${getConfigurationSource(option)}` : role;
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
        .map(o => `${o.id}:${o.label}:${o.direction}:${isResident ? getResidentOptionKey(o, process.nodeKind) : getGeneralOptionKey(o)}`)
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

// Takes some edges and how to key each one; returns them grouped by key,
// each group in the order of the edges.
function groupEdgesBy(edges: ProgramEdge[], getKey: (edge: ProgramEdge) => string): Map<string, ProgramEdge[]> {
  const groups = new Map<string, ProgramEdge[]>();
  for (const edge of edges) {
    const key = getKey(edge);
    groups.set(key, [...(groups.get(key) ?? []), edge]);
  }
  return groups;
}

// Takes the label edges of one output, in the order of the program, and the
// processes by id; returns the source stub that the first of them draws for
// all of them: the text and the process of each target.
function makeSourceStub(siblings: ProgramEdge[], processById: Map<string, ProgramProcess>): LabelEdgeSourceStub {
  return {
    targetTexts: siblings.map(sibling => {
      const process = processById.get(sibling.targetProcessId);
      return formatOptionText(process, process?.options.find(option => option.id === sibling.targetOptionId));
    }),
    targetProcessIds: siblings.map(sibling => sibling.targetProcessId),
  };
}

// Takes a program; returns what the adapter gives each of its label edges,
// by edge id.
function buildLabelEdgeData(program: Program): Map<string, LabelEdgeData> {

  const processById = new Map(program.processes.map(process => [process.id, process]));

  const labelEdges = program.edges.filter(isLabelEdge);
  const bySource = groupEdgesBy(labelEdges, getEdgeSourceKey);
  const byTarget = groupEdgesBy(labelEdges, getEdgeTargetKey);

  const data = new Map<string, LabelEdgeData>();

  for (const edge of labelEdges) {
    const sourceKey = getEdgeSourceKey(edge);
    const siblings = bySource.get(sourceKey)!;
    const intoTarget = byTarget.get(getEdgeTargetKey(edge))!;
    const sourceProcess = processById.get(edge.sourceProcessId);
    const sourceOption = sourceProcess?.options.find(option => option.id === edge.sourceOptionId);
    data.set(edge.id, {
      sourceKey,
      sourceText: formatOptionText(sourceProcess, sourceOption),
      // Only the first label edge of the output draws its stub, for all
      ...(siblings[0] === edge ? { sourceStub: makeSourceStub(siblings, processById) } : {}),
      targetIndex: intoTarget.indexOf(edge),
      targetCount: intoTarget.length,
      isFifo: sourceOption?.channel === "fifo",
    });
  }

  return data;

}

// How the canvas draws an edge that is not a label edge.
type EdgeShape = "fanout" | "selfloop" | "backedge" | "plain";

// Takes whether an edge joins a fanout family, whether it loops on its
// process and whether it goes back up; returns how it is drawn, the first
// that holds in that order.
function getEdgeShape(isFanoutEdge: boolean, selfLoop: boolean, goesBack: boolean): EdgeShape {
  if (isFanoutEdge) {
    return "fanout";
  }
  if (selfLoop) {
    return "selfloop";
  }
  return goesBack ? "backedge" : "plain";
}

// Takes a process, maybe missing, the id of one of its options and the
// direction of the option; returns how many options of that direction sit to
// the right of it on the canvas node, 0 for the rightmost or a missing one.
function countOptionsToTheRight(
  process: ProgramProcess | undefined,
  optionId: string,
  direction: "input" | "output"
): number {
  const options = process?.options.filter(option => option.direction === direction) ?? [];
  const index = options.findIndex(option => option.id === optionId);
  return index === -1 ? 0 : options.length - 1 - index;
}

/**
 * Takes a program, one of its edges that is not a label edge and the ids of
 * the options whose handles the canvas moves (see computeFlippedOptionIds);
 * returns the shape of the edge, whether it goes back up along the lane of
 * the back edges, and, for a fanout edge, its narrow end.
 */
function classifyEdge(
  program: Program,
  edge: ProgramEdge,
  flippedOptionIds: Set<string>
): { shape: EdgeShape; goesBack: boolean; narrowEnd?: "source" | "target" } {

  const { sourceProcess, sourceOption, targetProcess, targetOption } = findEdgeEnds(program, edge);

  const sourceIsFanout = isFanoutEndpoint(sourceProcess, sourceOption);
  const isFanoutEdge = sourceIsFanout || isFanoutEndpoint(targetProcess, targetOption);

  // A self-loop is drawn next to its own node (see SelfLoopEdge), not along
  // the lane of the back edges, which joins processes far apart
  const selfLoop = !isFanoutEdge && edge.sourceProcessId === edge.targetProcessId;

  // A flipped return edge between two processes that answer each other
  // already has its handles facing each other, so it never needs the detour
  // even though its target still sits at or above its source
  const isFlippedReturnEdge =
    flippedOptionIds.has(edge.sourceOptionId) && flippedOptionIds.has(edge.targetOptionId);

  // Whatever it looks like: a fanout edge that goes back up draws its wedge
  // along the detour too (see FanoutEdge)
  const goesBack = !selfLoop && !isFlippedReturnEdge && isBackEdge(sourceProcess, targetProcess);

  const shape = getEdgeShape(isFanoutEdge, selfLoop, goesBack);

  return isFanoutEdge
    ? { shape, goesBack, narrowEnd: sourceIsFanout ? "source" : "target" }
    : { shape, goesBack };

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

  // Computed once per call (not per edge): every back edge shares the same
  // detour lane, clear of every process in the program
  const maxProcessX = program.processes.length
    ? Math.max(...program.processes.map(process => process.position.x))
    : 0;

  const flippedOptionIds = computeFlippedOptionIds(program);

  return program.edges.map(edge => {

    const ends = {
      id: edge.id,
      source: edge.sourceProcessId,
      sourceHandle: edge.sourceOptionId,
      target: edge.targetProcessId,
      targetHandle: edge.targetOptionId,
    };

    // A label edge draws no route, so none of what follows applies to it
    const label = labelData.get(edge.id);
    if (label) {
      return { ...ends, type: "label", data: label };
    }

    const { shape, goesBack, narrowEnd } = classifyEdge(program, edge, flippedOptionIds);
    const { sourceProcess, sourceOption, targetProcess } = findEdgeEnds(program, edge);
    const isFifo = sourceOption?.channel === "fifo";

    // How many ports sit to the right of each end on its node: BackEdge and
    // SelfLoopEdge lift the detour of an edge higher the further left its
    // ports sit, so that the edges of one node do not overlap
    const ranks = () => ({
      sourceLeftRank: countOptionsToTheRight(sourceProcess, edge.sourceOptionId, "output"),
      targetLeftRank: countOptionsToTheRight(targetProcess, edge.targetOptionId, "input"),
    });
    const detour = () => ({ detourX: maxProcessX + BACK_EDGE_MARGIN, ...ranks() });

    let data: Record<string, unknown> | undefined;
    switch (shape) {
      case "fanout":
        data = { narrowEnd, isFifo, ...(goesBack ? detour() : {}) };
        break;
      case "selfloop":
        data = ranks();
        break;
      case "backedge":
        data = detour();
        break;
      case "plain":
        data = undefined;
        break;
    }

    return {
      ...ends,
      // Left out for a plain edge, rather than undefined, so that the merge
      // of React Flow, `{...defaultEdgeOptions, ...edge}`, keeps the default
      // type that ProgramCanvas configures (see its defaultEdgeOptions)
      ...(shape === "plain" ? {} : { type: shape }),
      data,
      style: isFifo ? { strokeDasharray: "6 4" } : undefined,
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
