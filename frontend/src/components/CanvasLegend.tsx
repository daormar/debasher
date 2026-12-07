import { useState } from "react";
import type { ReactNode } from "react";

import { WIRING_EDGE_COLOR } from "../adapters/reactFlowAdapter";
import type { ProgramType } from "../models/program";
import {
  GENERAL_STATUS_MEANINGS,
  RESIDENT_STATUS_MEANINGS,
  getProcessNodeBackground,
} from "../models/processStatus";
import type { ProcessRunStatus } from "../models/processStatus";
import { InitiatorMark, NodeKindChip, NoticeMark, ObserveMark, OutsideMark, TriggerMark } from "./NodeMarks";

function LegendRow({ mark, children }: { mark: ReactNode; children: ReactNode }) {
  return (
    <div style={{ display: "flex", alignItems: "flex-start", gap: 8 }}>
      <div style={{ flex: "0 0 auto", minWidth: 24, display: "flex", justifyContent: "center" }}>
        {mark}
      </div>
      <div>{children}</div>
    </div>
  );
}

function Heading({ children }: { children: ReactNode }) {
  return <div style={{ fontWeight: "bold", marginTop: 4 }}>{children}</div>;
}

function StatusRows({ meanings }: { meanings: { status: ProcessRunStatus; meaning: string }[] }) {
  return (
    <>
      {meanings.map(({ status, meaning }) => (
        <LegendRow
          key={status}
          mark={
            <span
              style={{
                display: "inline-block",
                width: 18,
                height: 12,
                border: "1px solid #999",
                borderRadius: 3,
                background: getProcessNodeBackground(status),
              }}
            />
          }
        >
          <b>{status}</b>: {meaning}
        </LegendRow>
      ))}
    </>
  );
}

// A small box drawn with the border of a canvas node.
function BorderSample({ border, double }: { border: string; double?: boolean }) {
  return (
    <span
      style={{
        display: "inline-block",
        width: 16,
        height: 10,
        border,
        borderRadius: 2,
        outline: double ? border : undefined,
        outlineOffset: double ? 2 : undefined,
      }}
    />
  );
}

// The hollow handle of an option that takes no connection.
function HollowHandleSample() {
  return (
    <span
      style={{
        display: "inline-block",
        width: 6,
        height: 6,
        borderRadius: "50%",
        border: "1px solid #555",
        background: "#fff",
      }}
    />
  );
}

// A short edge, as a polyline in a 24 by 12 box.
function EdgeSample({ points, dash, color = "#999" }: { points: string; dash?: string; color?: string }) {
  return (
    <svg width={24} height={12} viewBox="0 0 24 12">
      <polyline points={points} fill="none" stroke={color} strokeWidth={1.5} strokeDasharray={dash} />
    </svg>
  );
}

// The stub of a label edge: a short line, a ring, and the start of a text
// running up.
function LabelEdgeSample() {
  return (
    <svg width={24} height={12} viewBox="0 0 24 12">
      <polyline points="2,6 9,6" fill="none" stroke="#888" strokeWidth={1.5} />
      <circle cx={11.5} cy={6} r={2.5} fill="#fff" stroke="#888" strokeWidth={1.5} />
      <polyline points="16,6 23,6" fill="none" stroke="#888" strokeWidth={3} strokeDasharray="1 1" />
    </svg>
  );
}

// The row of a label edge, the same in both legends.
function LabelEdgeRow() {
  return (
    <LegendRow mark={<LabelEdgeSample />}>
      A label edge: a stub at each end naming the other, drawn instead of a
      line from the menu of the edge.
    </LegendRow>
  );
}

// The rows that both legends share: the double border of a process of
// several tasks, and the edges that a fanout family, a cycle or a
// self-loop draw. `noun` is what the canvas nodes are.
function DoubleBorderRow({ noun }: { noun: string }) {
  return (
    <LegendRow mark={<BorderSample border="1px solid #999" double />}>
      Double: array or generator mode, {noun === "node"
        ? "each task a node of its own."
        : "a task for each element or index."}
    </LegendRow>
  );
}

function FanoutRows() {
  return (
    <>
      <LegendRow
        mark={
          <svg width={24} height={12} viewBox="0 0 24 12">
            <polygon points="0,5 24,1 24,11 0,7" fill="#999" />
          </svg>
        }
      >
        A fanout: one becomes many, narrow at the fanout family.
      </LegendRow>
      <LegendRow
        mark={<span style={{ fontSize: 10 }}>-outf<span style={{ color: "#c0392b" }}>-ith</span></span>}
      >
        A fanout family: as many options as another option says.
      </LegendRow>
    </>
  );
}

function DetourRow({ noun }: { noun: string }) {
  return (
    <LegendRow mark={<EdgeSample points="4,11 4,9 22,9 22,1 10,1 10,3" />}>
      Around the {noun}s, on the right: an edge that goes back up, or a
      self-loop around its own {noun}.
    </LegendRow>
  );
}

/** What the canvas of a general program draws. */
function GeneralLegend() {
  return (
    <>
      <Heading>Process status</Heading>
      <StatusRows meanings={GENERAL_STATUS_MEANINGS} />

      <Heading>Borders</Heading>
      <DoubleBorderRow noun="process" />
      <LegendRow mark={<BorderSample border="1px dashed #999" />}>
        Dashed: manual mode.
      </LegendRow>
      {/* Red, with the saturation and lightness of every group color (see
          getGroupColor). */}
      <LegendRow mark={<BorderSample border="2px solid hsl(0, 65%, 45%)" />}>
        Colored, with a badge: a group brought in by "Add program".
      </LegendRow>

      <Heading>Handles</Heading>
      <LegendRow mark={<HollowHandleSample />}>
        A hollow handle takes no connection: its tag says where the value
        comes from (cmdline, shaping, spec or flag).
      </LegendRow>

      <Heading>Edges</Heading>
      <LegendRow mark={<EdgeSample points="0,6 24,6" />}>
        From a file or a value.
      </LegendRow>
      <LegendRow mark={<EdgeSample points="0,6 24,6" dash="6 4" />}>
        From a FIFO.
      </LegendRow>
      <DetourRow noun="process" />
      <LabelEdgeRow />
      <FanoutRows />
    </>
  );
}

/** What the canvas of a resident program draws. */
function ResidentLegend() {
  return (
    <>
      <Heading>Process status</Heading>
      <StatusRows meanings={RESIDENT_STATUS_MEANINGS} />

      <Heading>Node marks</Heading>
      <LegendRow mark={<NodeKindChip kind="FBPProcess" />}>
        The node kind, on a band with the name and the marks.
      </LegendRow>
      <LegendRow mark={<NodeKindChip kind="Supervisor" />}>
        The Supervisor, on a band in the blue gray of its wiring.
      </LegendRow>
      <LegendRow mark={<InitiatorMark />}>
        An initiator: rounds start there.
      </LegendRow>
      <LegendRow mark={<ObserveMark />}>
        Observes the world outside the program.
      </LegendRow>
      <LegendRow mark={<NoticeMark level="info" title="A notice" />}>
        A notice of the node, which its tooltip gives; dimmed while the node
        does not run.
      </LegendRow>
      <LegendRow mark={<NoticeMark level="warning" title="A warning notice" />}>
        A notice of level warning.
      </LegendRow>

      <Heading>Borders</Heading>
      <DoubleBorderRow noun="node" />

      <Heading>Handles</Heading>
      <LegendRow mark={<OutsideMark kind="externalInput" />}>
        Above an input: written from outside the program.
      </LegendRow>
      <LegendRow mark={<OutsideMark kind="readOutside" />}>
        Below an output: read outside the program.
      </LegendRow>
      <LegendRow mark={<HollowHandleSample />}>
        A hollow handle takes no connection: its tag says where the value
        comes from (cmdline, shaping, spec, flag or fixed).
      </LegendRow>
      <LegendRow mark={<TriggerMark />}>
        A port of a channel of triggers in the Supervisor wiring: an
        initiator port of the Supervisor, or the control port of an
        initiator.
      </LegendRow>

      <Heading>Edges</Heading>
      <LegendRow mark={<EdgeSample points="0,6 24,6" dash="6 4" />}>
        A FIFO from a business output to a business input.
      </LegendRow>
      <DetourRow noun="node" />
      <LabelEdgeRow />
      <LegendRow mark={<EdgeSample points="0,6 24,6" dash="2 4" color={WIRING_EDGE_COLOR} />}>
        The Supervisor wiring, read only, shown from the menu of the
        Supervisor.
      </LegendRow>
      <FanoutRows />
    </>
  );
}

/**
 * The legend of the canvas, which the user can fold: what each process
 * status means in a program of this type, and what the canvas draws to tell
 * its processes and edges apart. Whether it is folded belongs to the tab.
 */
export default function CanvasLegend({ programType }: { programType: ProgramType }) {

  const [isOpen, setOpen] = useState(true);

  return (

    <div
      data-legend={isOpen ? "open" : "folded"}
      data-legend-type={programType}
      style={{
        width: isOpen ? 250 : undefined,
        background: "#fff",
        border: "1px solid #ccc",
        borderRadius: 4,
        fontSize: 11,
        boxShadow: "0 1px 3px rgba(0, 0, 0, 0.15)",
        // Within the height that its panel leaves it, above the minimap:
        // the rows scroll, the button that folds it stays in view.
        display: "flex",
        flexDirection: "column",
        minHeight: 0,
      }}
    >

      <button
        onClick={() => setOpen(open => !open)}
        style={{
          width: "100%",
          textAlign: "left",
          border: "none",
          background: "none",
          padding: "6px 8px",
          fontWeight: "bold",
          cursor: "pointer",
          flexShrink: 0,
        }}
      >
        {isOpen ? "▾ Legend" : "▸ Legend"}
      </button>

      {isOpen && (

        <div style={{ padding: "0 8px 8px", display: "flex", flexDirection: "column", gap: 6, overflowY: "auto", minHeight: 0 }}>
          {programType === "resident" ? <ResidentLegend /> : <GeneralLegend />}
        </div>

      )}

    </div>

  );

}
