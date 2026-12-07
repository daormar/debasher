import { useContext, useEffect, useRef, type RefObject } from "react";
import { Position, getBezierPath, useReactFlow } from "@xyflow/react";
import type { EdgeProps } from "@xyflow/react";

import type { LabelEdgeData } from "../adapters/reactFlowAdapter";
import { computeTargetStubShift, describeSourceStub } from "../models/edgeDisplay";
import { LABEL_RING_RADIUS, computeLabelStub } from "./edgeRoutes";
import { LabelEdgeFocusContext, showsGhost } from "./labelEdgeFocus";
import type { LabelEdgeHover } from "./labelEdgeFocus";

// Longest text (characters) a stub shows; a longer one is cut, and its
// tooltip has it whole. Its length on the canvas stays below the usual gap
// between two rows of processes.
const MAX_TEXT_LENGTH = 24;

const COLOR = "#888";
const SELECTED_COLOR = "var(--xy-edge-stroke-selected-default, #555)";

// Takes the text of a stub; returns it cut to MAX_TEXT_LENGTH, with an
// ellipsis when it was longer.
function shortenText(text: string): string {
  return text.length > MAX_TEXT_LENGTH ? `${text.slice(0, MAX_TEXT_LENGTH - 1)}…` : text;
}

// Takes the group of a stub, whether a click on it selects its edge, and what
// a double click on it does; catches both before they reach the canvas: the
// double click, which would zoom the canvas in too, and the click of a stub
// that is not selectable, which would select the edge.
function useStubClicks(groupRef: RefObject<SVGGElement | null>, selectable: boolean, onJump: () => void) {

  // The latest onJump, so that the listeners need not be set again when it
  // changes
  const onJumpRef = useRef(onJump);
  onJumpRef.current = onJump;

  useEffect(() => {
    const group = groupRef.current;
    if (!group) {
      return;
    }
    const onDoubleClick = (event: MouseEvent) => {
      event.stopPropagation();
      onJumpRef.current();
    };
    const onClick = (event: MouseEvent) => {
      event.stopPropagation();
    };
    group.addEventListener("dblclick", onDoubleClick);
    if (!selectable) {
      group.addEventListener("click", onClick);
    }
    return () => {
      group.removeEventListener("dblclick", onDoubleClick);
      group.removeEventListener("click", onClick);
    };
  }, [groupRef, selectable]);

}

/**
 * Takes where a handle is and what its stub says and does (`hover` to set
 * under the pointer, `onJump` on a double click, whether a click selects
 * the edge, and `end`, which end of the edge it is, for the context menu of
 * the canvas); returns one stub of a label edge: a short line out of the
 * handle, a ring, and its text, which runs away from the node.
 */
function LabelStub({
  x,
  y,
  side,
  shift,
  text,
  title,
  hover,
  dashed,
  color,
  selectable,
  end,
  onJump,
}: {
  x: number;
  y: number;
  side: "top" | "bottom";
  shift: number;
  text: string;
  title: string;
  hover: LabelEdgeHover;
  dashed: boolean;
  color: string;
  selectable: boolean;
  end: "source" | "target";
  onJump: () => void;
}) {

  const { setHover } = useContext(LabelEdgeFocusContext);

  const groupRef = useRef<SVGGElement>(null);

  useStubClicks(groupRef, selectable, onJump);

  const { line, ring, textAt } = computeLabelStub(x, y, side, shift);

  // The same line, wide and transparent to catch the pointer, and drawn
  const points = line.map(([px, py]) => `${px},${py}`).join(" ");

  return (
    <g
      ref={groupRef}
      className="label-edge-stub"
      data-label-edge-end={end}
      style={{ cursor: "pointer" }}
      onMouseEnter={() => setHover(hover)}
      onMouseLeave={() => setHover(null)}
    >
      <title>{title}</title>
      <polyline
        points={points}
        fill="none"
        stroke="transparent"
        strokeWidth={10}
        pointerEvents="stroke"
      />
      <polyline
        points={points}
        fill="none"
        stroke={color}
        strokeWidth={1.5}
        strokeDasharray={dashed ? "3 2" : undefined}
        pointerEvents="none"
      />
      <circle
        cx={ring[0]}
        cy={ring[1]}
        r={LABEL_RING_RADIUS}
        fill="#fff"
        stroke={color}
        strokeWidth={1.5}
        pointerEvents="all"
      />
      {/* On a white halo that keeps it legible over a line or another stub */}
      <text
        x={textAt[0]}
        y={textAt[1]}
        transform={`rotate(-90 ${textAt[0]} ${textAt[1]})`}
        textAnchor={side === "top" ? "start" : "end"}
        dominantBaseline="central"
        fontSize={10}
        fill={color}
        stroke="#fff"
        strokeWidth={3}
        paintOrder="stroke"
        pointerEvents="all"
      >
        {shortenText(text)}
      </text>
    </g>
  );

}

/**
 * Takes the props that the canvas gives an edge, with the data of a label
 * edge (see LabelEdgeData); returns the edge drawn as a stub at each handle
 * instead of a line: the stub at the target names the source, the one at
 * the source, drawn by one label edge of the output only, names its target
 * or how many there are, and a faint ghost of the line shows while the edge
 * has the attention of the user (see showsGhost).
 */
export default function LabelEdge({
  id,
  source,
  target,
  sourceX,
  sourceY,
  targetX,
  targetY,
  sourcePosition,
  targetPosition,
  data,
  selected,
}: EdgeProps) {

  const label = data as LabelEdgeData;

  const focus = useContext(LabelEdgeFocusContext);

  const { fitView, getZoom } = useReactFlow();

  // Takes the ids of processes; brings them into view, never zooming in
  const bringIntoView = (processIds: string[]) => {
    void fitView({
      nodes: processIds.map(processId => ({ id: processId })),
      duration: 300,
      maxZoom: getZoom(),
      padding: 0.3,
    });
  };

  const color = selected ? SELECTED_COLOR : COLOR;

  const ghost = showsGhost(focus, {
    id,
    source,
    target,
    sourceKey: label.sourceKey,
    selected: !!selected,
  });

  const [ghostPath] = getBezierPath({
    sourceX,
    sourceY,
    sourcePosition,
    targetX,
    targetY,
    targetPosition,
  });

  const sourceStub = label.sourceStub;

  const sourceStubShows = sourceStub && describeSourceStub(sourceStub);

  return (
    <>
      {ghost && (
        <path
          d={ghostPath}
          fill="none"
          stroke={color}
          strokeWidth={1}
          strokeDasharray="2 3"
          opacity={0.6}
          pointerEvents="none"
        />
      )}

      <LabelStub
        x={targetX}
        y={targetY}
        side={targetPosition === Position.Bottom ? "bottom" : "top"}
        shift={computeTargetStubShift(label.targetIndex, label.targetCount)}
        text={label.sourceText}
        title={`From ${label.sourceText}. Double-click to bring it into view.`}
        hover={{ edgeId: id }}
        dashed={label.isFifo}
        color={color}
        selectable
        end="target"
        onJump={() => bringIntoView([source])}
      />

      {/* A source stub of several edges selects none of them, so that the
          delete key never removes one that the user did not pick */}
      {sourceStub && sourceStubShows && (
        <LabelStub
          x={sourceX}
          y={sourceY}
          side={sourcePosition === Position.Top ? "top" : "bottom"}
          shift={0}
          text={sourceStubShows.text}
          title={sourceStubShows.title}
          hover={{ sourceKey: label.sourceKey }}
          dashed={label.isFifo}
          color={color}
          selectable={!sourceStubShows.isShared}
          end="source"
          onJump={() => bringIntoView(sourceStub.targetProcessIds)}
        />
      )}
    </>
  );

}
