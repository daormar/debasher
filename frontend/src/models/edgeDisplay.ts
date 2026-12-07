import type { EdgeDisplay, ProgramEdge } from "./edge";
import { edgeEndText, getEdgeTargetKey, isLabelEdge } from "./edge";
import type { Program } from "./program";

// One entry of the context menu of an edge: set how the canvas draws the
// given edges.
export interface EdgeDisplayAction {
  label: string;
  edgeIds: string[];
  display: EdgeDisplay;
}

/**
 * Takes a program, the id of an edge and whether the menu was opened from
 * a source stub shared by several label edges; returns the entries of the
 * context menu of the edge: the other way of drawing the edge itself, with
 * the other edges into its input when it is a fan-in, and, when its output
 * has more than one edge, drawing all of them one way or the other,
 * whichever would change one of them.
 */
export function listEdgeDisplayActions(
  program: Program,
  edgeId: string,
  fromSharedSourceStub = false
): EdgeDisplayAction[] {

  const edge = program.edges.find(e => e.id === edgeId);

  if (!edge) {
    return [];
  }

  const actions: EdgeDisplayAction[] = [];

  // From a shared source stub the user picked no single edge, so the menu
  // is about the output only
  if (!fromSharedSourceStub) {
    actions.push(describeOwnEntry(program, edge));
  }

  // Every edge of the output counts, lines and label edges alike: the menu
  // offers to draw them all one way
  const siblings = program.edges.filter(
    e => e.sourceProcessId === edge.sourceProcessId && e.sourceOptionId === edge.sourceOptionId
  );

  // A single edge has no output entries: its own entry does the same
  if (siblings.length > 1) {

    const sourceProcess = program.processes.find(process => process.id === edge.sourceProcessId);
    const sourceOption = sourceProcess?.options.find(option => option.id === edge.sourceOptionId);
    const output = edgeEndText(sourceProcess?.name ?? "?", sourceOption?.label ?? "?");
    const edgeIds = siblings.map(e => e.id);

    // Each way is offered only when it would change at least one edge
    if (siblings.some(e => !isLabelEdge(e))) {
      actions.push({ label: `Show the ${siblings.length} edges of ${output} as labels`, edgeIds, display: "label" });
    }

    if (siblings.some(isLabelEdge)) {
      actions.push({ label: `Show the ${siblings.length} edges of ${output} as lines`, edgeIds, display: "line" });
    }

  }

  return actions;

}

// Takes a program and one of its edges; returns the entry of the menu that
// draws the edge the other way: the edge alone, or, into an input with
// fan-in, every edge into that input, which are drawn alike (see
// setEdgeDisplay).
function describeOwnEntry(program: Program, edge: ProgramEdge): EdgeDisplayAction {
  const display: EdgeDisplay = isLabelEdge(edge) ? "line" : "label";
  const intoInput = program.edges.filter(e => getEdgeTargetKey(e) === getEdgeTargetKey(edge));
  if (intoInput.length === 1) {
    return { label: display === "line" ? "Show as line" : "Show as label", edgeIds: [edge.id], display };
  }
  const targetProcess = program.processes.find(process => process.id === edge.targetProcessId);
  const targetOption = targetProcess?.options.find(option => option.id === edge.targetOptionId);
  const input = edgeEndText(targetProcess?.name ?? "?", targetOption?.label ?? "?");
  return {
    label: `Show the ${intoInput.length} edges into ${input} as ${display === "line" ? "lines" : "labels"}`,
    edgeIds: intoInput.map(e => e.id),
    display,
  };
}

// Horizontal distance (px) between the stubs of the label edges that reach
// one input, drawn side by side.
export const TARGET_STUB_SPACING = 12;

// Takes the place of a label edge among those that reach its input and how
// many they are; returns how far its target stub moves along the handle, the
// stubs centred on it.
export function computeTargetStubShift(index: number, count: number): number {
  return (index - (count - 1) / 2) * TARGET_STUB_SPACING;
}

/**
 * Takes the source stub of an output, with the text of each target; returns
 * what the stub shows: its text (the input, or how many inputs), its
 * tooltip, and whether several label edges share it, in which case it
 * selects none of them and its context menu has only the entries of the
 * whole output.
 */
export function describeSourceStub(sourceStub: { targetTexts: string[] }): {
  text: string;
  title: string;
  isShared: boolean;
} {
  const count = sourceStub.targetTexts.length;
  const isShared = count > 1;
  return {
    text: isShared ? `${count} inputs` : sourceStub.targetTexts[0],
    title: `To ${sourceStub.targetTexts.join(", ")}. Double-click to bring ${isShared ? "them" : "it"} into view.`,
    isShared,
  };
}

