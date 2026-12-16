import type { ProgramEdge } from "./edge";
import { findEdgeEnds } from "./edge";
import type { ProgramOption } from "./option";
import type { Program } from "./program";
import { isFanoutEndpoint } from "./connections";

// Where the options of a process node are drawn, top or bottom, which the
// canvas and the reordering of the options share.

/**
 * Takes a program; returns the ids of the options whose handle goes on the
 * side opposite to the usual one (top for an input, bottom for an output), so
 * that the edge between them is short: for two processes that answer each
 * other through fifos, one above the other, the two options of the edge that
 * goes back up.
 */
export function computeFlippedOptionIds(program: Program): Set<string> {

  const byPair = new Map<string, { forward: ProgramEdge[]; backward: ProgramEdge[] }>();

  for (const edge of program.edges) {

    const { sourceProcess, sourceOption, targetProcess, targetOption } = findEdgeEnds(program, edge);

    if (!sourceProcess || !targetProcess || sourceOption?.channel !== "fifo") {
      continue;
    }
    if (isFanoutEndpoint(sourceProcess, sourceOption) || isFanoutEndpoint(targetProcess, targetOption)) {
      continue;
    }

    const [firstId, secondId] = [sourceProcess.id, targetProcess.id].sort();
    const pairKey = `${firstId}|${secondId}`;
    const entry = byPair.get(pairKey) ?? { forward: [], backward: [] };

    if (sourceProcess.id === firstId) {
      entry.forward.push(edge);
    } else {
      entry.backward.push(edge);
    }

    byPair.set(pairKey, entry);

  }

  const flippedOptionIds = new Set<string>();

  for (const { forward, backward } of byPair.values()) {

    if (forward.length === 0 || backward.length === 0) {
      continue;
    }

    const firstProcess = program.processes.find(process => process.id === forward[0].sourceProcessId)!;
    const secondProcess = program.processes.find(process => process.id === backward[0].sourceProcessId)!;

    if (firstProcess.position.y === secondProcess.position.y) {
      continue;
    }

    const lowerIsFirst = firstProcess.position.y > secondProcess.position.y;
    const returnEdge = lowerIsFirst ? forward[0] : backward[0];

    flippedOptionIds.add(returnEdge.sourceOptionId);
    flippedOptionIds.add(returnEdge.targetOptionId);

  }

  return flippedOptionIds;

}

// Takes an option and the ids of the flipped ones (see
// computeFlippedOptionIds); returns the edge of its canvas node where its
// handle is drawn. The canvas and the list of the Inspector that reorders the
// options share it, so that the list shows as neighbors those that are so on
// the canvas.
export function optionRow(
  option: ProgramOption,
  flippedOptionIds: Set<string>
): "top" | "bottom" {
  return (option.direction === "input") !== flippedOptionIds.has(option.id)
    ? "top"
    : "bottom";
}

// Takes a program, the id of a process, one of its two rows and the ids of the
// options of the row in their new order; returns the options of the process
// with the row in that order and the other one left in place, or null when
// there is no such process or the order does not list the whole row.
export function reorderOptionRow(
  program: Program,
  processId: string,
  row: "top" | "bottom",
  orderedIds: string[]
): ProgramOption[] | null {

  const process = program.processes.find(p => p.id === processId);

  if (!process) {
    return null;
  }

  const flippedOptionIds = computeFlippedOptionIds(program);

  const rowIndices = process.options.reduce<number[]>(
    (indices, o, i) => optionRow(o, flippedOptionIds) === row ? [...indices, i] : indices,
    []
  );

  if (rowIndices.length !== orderedIds.length) {
    return null;
  }

  const optionsById = new Map(process.options.map(o => [o.id, o]));
  const options = [...process.options];

  rowIndices.forEach((index, i) => {
    const option = optionsById.get(orderedIds[i]);
    if (option) {
      options[index] = option;
    }
  });

  return options;

}
