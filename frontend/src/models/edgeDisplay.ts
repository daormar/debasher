import type { EdgeDisplay } from "./edge";
import { edgeEndText, isLabelEdge } from "./edge";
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
 * context menu of the edge: the other way of drawing the edge itself, and,
 * when its output has more than one edge, drawing all of them one way or
 * the other, whichever would change one of them.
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
    actions.push(
      isLabelEdge(edge)
        ? { label: "Show as line", edgeIds: [edge.id], display: "line" }
        : { label: "Show as label", edgeIds: [edge.id], display: "label" }
    );
  }

  const siblings = program.edges.filter(
    e => e.sourceProcessId === edge.sourceProcessId && e.sourceOptionId === edge.sourceOptionId
  );

  if (siblings.length > 1) {

    const sourceProcess = program.processes.find(process => process.id === edge.sourceProcessId);
    const sourceOption = sourceProcess?.options.find(option => option.id === edge.sourceOptionId);
    const output = edgeEndText(sourceProcess?.name ?? "?", sourceOption?.label ?? "?");
    const edgeIds = siblings.map(e => e.id);

    if (siblings.some(e => !isLabelEdge(e))) {
      actions.push({ label: `Show the ${siblings.length} edges of ${output} as labels`, edgeIds, display: "label" });
    }

    if (siblings.some(isLabelEdge)) {
      actions.push({ label: `Show the ${siblings.length} edges of ${output} as lines`, edgeIds, display: "line" });
    }

  }

  return actions;

}
