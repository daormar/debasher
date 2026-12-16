import type { Position } from "./position";
import type { Program } from "./program";

// Where the canvas places processes whose position nobody chose: those of an
// imported program, whose module says nothing about positions, those that an
// agent adds, and those that "Add program" brings in. The rule of the layers is
// written again in api/layout.py, for the processes to which a topology file
// gives no position, as those of a program described with the SDK: a change
// here goes there too, or the two kinds of program open with their processes
// placed in different ways.

const START_X = 100;
const START_Y = 100;
const X_SPACING = 220;
const Y_SPACING = 160;

/**
 * Takes a program; returns it with its processes placed in layers by the
 * depth of their connections: a process that feeds another is placed above
 * it (smaller y), so that the edges run down the canvas, from the outputs
 * along the bottom of a process to the inputs along the top of the next.
 */
export function layoutProcesses(program: Program): Program {
  return placeInLayers(program, computeProcessLayers(program));
}

/**
 * Takes a program; returns the layer of each of its processes, by id: 0 for
 * a process that no other one feeds, and otherwise one more than the
 * deepest of the processes that feed it.
 */
export function computeProcessLayers(program: Program): Map<string, number> {

  const layer = new Map(program.processes.map(process => [process.id, 0]));

  // Longest-path relaxation, as in Bellman-Ford: after k passes, every
  // process whose longest path from a process that nothing feeds has at most
  // k edges is in its layer, so as many passes as processes reach the
  // fixpoint of the acyclic part, whatever the order of the edges; the cap
  // ends a cycle between processes (through FIFOs) with some layering rather
  // than chasing an ever-growing layer
  for (let pass = 0; pass < program.processes.length; pass++) {
    let changed = false;
    for (const edge of program.edges) {
      const sourceLayer = layer.get(edge.sourceProcessId);
      const targetLayer = layer.get(edge.targetProcessId);
      if (sourceLayer === undefined || targetLayer === undefined) {
        continue;
      }
      // A self-loop says nothing about the order of two processes, and would
      // only push its process down on every pass
      if (edge.sourceProcessId === edge.targetProcessId) {
        continue;
      }
      if (sourceLayer + 1 > targetLayer) {
        layer.set(edge.targetProcessId, sourceLayer + 1);
        changed = true;
      }
    }
    if (!changed) {
      break;
    }
  }

  return layer;

}

// Takes a program and the layer of each of its processes; returns the
// program with each process placed in its layer, those of a layer side by
// side in their order in the program, for a layout that is the same each
// time.
function placeInLayers(program: Program, layers: Map<string, number>): Program {
  const nextXByLayer = new Map<number, number>();
  return {
    ...program,
    processes: program.processes.map(process => {
      const processLayer = layers.get(process.id)!;
      const x = nextXByLayer.get(processLayer) ?? START_X;
      nextXByLayer.set(processLayer, x + X_SPACING);
      return { ...process, position: { x, y: START_Y + processLayer * Y_SPACING } };
    }),
  };
}

// Takes a program; returns where a process added to it goes: to the right of
// the rightmost process, at the height of the first layer, so that it
// overlaps none.
export function findNextFreePosition(program: Program): Position {
  if (program.processes.length === 0) {
    return { x: START_X, y: START_Y };
  }
  const rightmost = Math.max(...program.processes.map(process => process.position.x));
  return { x: rightmost + X_SPACING, y: START_Y };
}
