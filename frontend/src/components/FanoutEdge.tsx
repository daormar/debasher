import type { EdgeProps } from "@xyflow/react";

import { WIRING_EDGE_COLOR } from "../adapters/reactFlowAdapter";
import { computeBackEdgeRoute, computeTaperedBand } from "./edgeRoutes";
import type { BackEdgeRouteData, Point } from "./edgeRoutes";

// Half-widths (px) at the narrow ("standard" family option) and wide
// ("array" process) ends of the wedge.
const NARROW_HALF_WIDTH = 1.5;
const WIDE_HALF_WIDTH = 6;

// Minimum half-width (px) of the invisible click/hit-test area, so the
// wedge stays easy to select near its narrow end even though it's only
// NARROW_HALF_WIDTH*2 px wide visually there. Plain edges get an
// equivalent generous hit area for free from ReactFlow's own
// `react-flow__edge-interaction` path; this wedge has to add its own.
const MIN_HIT_HALF_WIDTH = 8;

/**
 * A scatter/gather connection between a "standard" process's fanout
 * family option (see isFanoutOption) and the paired "array" process:
 * drawn as a filled wedge, narrow at the family end and wide at the
 * array end, so the single edge visually reads as "one becomes many"
 * rather than a plain 1:1 connection. The wedge follows the route of
 * the edge: a straight line, or the detour of a back edge when its
 * target sits at or above its source.
 */
export default function FanoutEdge({
  sourceX,
  sourceY,
  targetX,
  targetY,
  data,
  selected,
}: EdgeProps) {

  const fanoutData = data as
    | ({ narrowEnd?: "source" | "target"; isFifo?: boolean; wiring?: boolean } & BackEdgeRouteData)
    | undefined;
  const narrowEnd = fanoutData?.narrowEnd ?? "source";
  const isFifo = fanoutData?.isFifo ?? false;
  // An edge of the Supervisor wiring keeps the color and the dots of the
  // other edges of the wiring (see deriveSupervisorWiring).
  const isWiring = fanoutData?.wiring ?? false;

  // Standard/FIFO edges pick up ReactFlow's built-in selected-edge
  // highlight for free, since it targets the `react-flow__edge-path`
  // class BaseEdge renders. This edge draws its own filled polygon
  // instead, so it has to mirror that highlight color itself.
  const fill = getFanoutFill(selected, isWiring);

  const sourceHalfWidth = narrowEnd === "source" ? NARROW_HALF_WIDTH : WIDE_HALF_WIDTH;
  const targetHalfWidth = narrowEnd === "source" ? WIDE_HALF_WIDTH : NARROW_HALF_WIDTH;

  // The route that the edge would take if it were not a fanout edge: the
  // detour of a back edge when the adapter gives one, a straight line
  // otherwise. The wedge is drawn along it.
  const route: Point[] = fanoutData?.detourX !== undefined
    ? computeBackEdgeRoute(sourceX, sourceY, targetX, targetY, fanoutData)
    : [[sourceX, sourceY], [targetX, targetY]];

  const wedgePoints = (sourceHW: number, targetHW: number) =>
    computeTaperedBand(route, sourceHW, targetHW)
      .map(([x, y]) => `${x},${y}`)
      .join(" ");

  const points = wedgePoints(sourceHalfWidth, targetHalfWidth);
  const hitPoints = wedgePoints(
    Math.max(sourceHalfWidth, MIN_HIT_HALF_WIDTH),
    Math.max(targetHalfWidth, MIN_HIT_HALF_WIDTH),
  );

  // A FIFO-backed fanout is filled lighter and outlined with the same
  // dashed stroke used for plain FIFO edges (see reactFlowAdapter's
  // strokeDasharray), so the wedge still reads as a FIFO connection
  // instead of a solid, always-connected one.
  return (
    <>
      <polygon points={hitPoints} fill="transparent" pointerEvents="all" />
      <polygon
        points={points}
        fill={fill}
        fillOpacity={isFifo ? 0.35 : 1}
        stroke={isFifo ? fill : "none"}
        strokeDasharray={getFanoutDash(isWiring, isFifo)}
        pointerEvents="none"
      />
    </>
  );

}

// Takes whether the edge is selected and whether it is of the Supervisor
// wiring; returns the color of its polygon.
function getFanoutFill(selected: boolean | undefined, isWiring: boolean): string {
  if (selected) {
    return "var(--xy-edge-stroke-selected-default, #555)";
  }
  return isWiring ? WIRING_EDGE_COLOR : "#999";
}

// Takes whether the edge is of the Supervisor wiring and whether it is a
// FIFO; returns the dashes of its outline: dotted for the wiring, dashed for
// a FIFO, none otherwise.
function getFanoutDash(isWiring: boolean, isFifo: boolean): string | undefined {
  if (isWiring) {
    return "2 4";
  }
  return isFifo ? "6 4" : undefined;
}
