import {
  Handle,
  Position,
} from "@xyflow/react";

import type {
  NodeProps,
  Node,
} from "@xyflow/react";

import type { ProgramProcessData, WiringHandle } from "../adapters/reactFlowAdapter";
import type { ProgramOption } from "../models/option";
import type { ProgramProcess } from "../models/process";
import { listRepeatedOptionLabels } from "../models/process";
import {
  describeNodeTarget,
  getConfigurationSource,
  makeNoHoldFifosOption,
  getPotentialNodeOptionRole,
  observesOutside,
} from "../models/node";
import { WIRING_EDGE_COLOR } from "../adapters/reactFlowAdapter";
import { optionRow } from "../models/optionLayout";
import { getFanoutBaseLabel, isFanoutOption, getOptionValueSource } from "../models/option";
import { getProcessNodeBackground } from "../models/processStatus";
import {
  HEAD_BAND_COLOR,
  InitiatorMark,
  NodeKindChip,
  NoticeMark,
  ObserveMark,
  OutsideMark,
  SUPERVISOR_HEAD_BAND_COLOR,
  TriggerMark,
} from "./NodeMarks";
import { useProgram } from "../store/ProgramContext";
import { getNoticeMarkLevel, filterNoticesOfProcess, formatNoticeTooltip, type NodeNotice } from "../models/nodeState";
import { SELECTED_NODE_COLOR, getGroupColor } from "../utils/groupColor";

// What the tag of a hollow handle says, in full.
const VALUE_SOURCE_TITLE: Record<string, string> = {
  shaping: "Given on the command line of the program, only to decide the tasks of the process: no task receives it",
  cmdline: "Given on the command line of the program",
  spec: "Taken from the process specifications",
  flag: "A flag that the module always gives",
  fixed: "A value that the module gives",
};

function OptionLabel({ label, isFanout }: { label: string; isFanout: boolean }) {

  if (!isFanout) {
    return <>{label}</>;
  }

  return (
    <>
      {getFanoutBaseLabel(label)}
      <span style={{ color: "#c0392b" }}>-ith</span>
    </>
  );

}

/**
 * The handle of an option and its label, along the top or the bottom edge
 * of a canvas node, with the handle on the outer side of the label. In a
 * resident program an option whose data cross the border of the program
 * carries a mark outside its handle, and an external input's handle takes
 * no connection. An option whose value comes from elsewhere than a
 * connection has a hollow handle, which takes none either, and a tag after
 * its label that says where its value comes from.
 */
function OptionHandle({
  option,
  row,
  isFanout,
  connectable = true,
  outsideMark,
  valueSource,
}: {
  option: ProgramOption;
  row: "top" | "bottom";
  isFanout: boolean;
  connectable?: boolean;
  outsideMark?: "externalInput" | "readOutside";
  valueSource?: string;
}) {

  const handle = (
    <Handle
      id={option.id}
      type={option.direction === "input" ? "target" : "source"}
      position={row === "top" ? Position.Top : Position.Bottom}
      isConnectable={connectable}
      {...(valueSource ? { style: { background: "#fff", border: "1px solid #555" } } : {})}
    />
  );

  return (

    <div
      style={{
        position: "relative",
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        ...(row === "top" ? { paddingTop: 10 } : { paddingBottom: 10 }),
      }}
    >

      {outsideMark && (
        <div
          style={{
            position: "absolute",
            left: "50%",
            transform: "translateX(-50%)",
            lineHeight: 0,
            ...(row === "top" ? { top: -18 } : { bottom: -18 }),
          }}
        >
          <OutsideMark kind={outsideMark} />
        </div>
      )}

      {row === "top" && handle}

      <span
        title={isFanout ? "Fanout family option (dynamic count)" : undefined}
        style={{
          fontSize: 11,
          whiteSpace: "nowrap",
        }}
      >
        <OptionLabel label={option.label} isFanout={isFanout} />
        {valueSource && (
          <span
            data-value-source={valueSource}
            title={VALUE_SOURCE_TITLE[valueSource]}
            style={{ marginLeft: 4, fontSize: 9, color: "#888" }}
          >
            {valueSource}
          </span>
        )}
      </span>

      {row === "bottom" && handle}

    </div>

  );

}

/**
 * A handle of the Supervisor wiring, read only: it accepts no connection,
 * and its label is set apart from those of the options. A port of a channel
 * of triggers (the control port of an initiator, an initiator port of the
 * Supervisor) is a lightning bolt instead of the round handle, and the
 * manual trigger port of the Supervisor carries the mark of what is written
 * from outside the program, as an external input does.
 */
function WiringHandleView({ handle }: { handle: WiringHandle }) {

  const isTrigger = handle.kind === "trigger";

  const handleElement = (
    <Handle
      id={handle.id}
      type={handle.type}
      position={handle.row === "top" ? Position.Top : Position.Bottom}
      isConnectable={false}
      style={
        isTrigger
          ? { width: 12, height: 14, minWidth: 0, minHeight: 0, background: "none", border: "none", lineHeight: 0 }
          : { background: WIRING_EDGE_COLOR, borderColor: WIRING_EDGE_COLOR }
      }
    >
      {isTrigger && <TriggerMark />}
    </Handle>
  );

  return (

    <div
      data-wiring-handle={handle.kind}
      style={{
        position: "relative",
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        ...(handle.row === "top" ? { paddingTop: 10 } : { paddingBottom: 10 }),
      }}
    >

      {handle.kind === "manual" && (
        <div
          style={{
            position: "absolute",
            left: "50%",
            transform: "translateX(-50%)",
            lineHeight: 0,
            top: -18,
          }}
        >
          <OutsideMark kind="externalInput" />
        </div>
      )}

      {handle.row === "top" && handleElement}

      <span
        style={{
          fontSize: 10,
          fontStyle: "italic",
          color: WIRING_EDGE_COLOR,
          whiteSpace: "nowrap",
        }}
      >
        {handle.label}
        {handle.tag && (
          <span data-wiring-tag={handle.tag} style={{ marginLeft: 4, fontSize: 9, fontStyle: "normal" }}>
            {handle.tag}
          </span>
        )}
      </span>

      {handle.row === "bottom" && handleElement}

    </div>

  );

}

/**
 * The head of a canvas node of a resident program: its name, its node kind
 * and the marks of an initiator, of a node that observes the outside world
 * and of the notice of its node (of its tasks, for an array), on a band that
 * groups them (see HEAD_BAND_COLOR), and, for a ProgramLauncher or a
 * DirectoryWatcher, its target: the general program that it launches, or the
 * directory that it watches. The notice mark is dimmed while the
 * process is not IN-PROGRESS: the notice is then that of the latest
 * incarnation of a node that no longer runs.
 */
function ResidentHead({ process, notices, status, programOptions }: {
  process: ProgramProcess;
  notices: NodeNotice[];
  status: string | undefined;
  programOptions: Record<string, string>;
}) {

  const noticeLevel = getNoticeMarkLevel(notices);

  const isSupervisor = process.nodeKind === "Supervisor";

  // The general program that a ProgramLauncher launches, or the directory
  // that a DirectoryWatcher watches, which otherwise show only in the
  // inspector
  const target = describeNodeTarget(process, programOptions);

  return (

    <div style={{ marginBottom: 12, textAlign: "center" }}>

      <div
        data-head={isSupervisor ? "supervisor" : "node"}
        style={{
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          gap: 4,
          background: isSupervisor ? SUPERVISOR_HEAD_BAND_COLOR : HEAD_BAND_COLOR,
          borderRadius: 6,
          padding: "4px 8px",
        }}
      >

        <div style={{ fontWeight: "bold" }}>
          {process.name}
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
          {process.nodeKind && <NodeKindChip kind={process.nodeKind} />}
          {process.initiator && <InitiatorMark />}
          {observesOutside(process) && <ObserveMark />}
          {noticeLevel && (
            <NoticeMark level={noticeLevel} title={formatNoticeTooltip(notices)} dimmed={status !== "IN-PROGRESS"} />
          )}
        </div>

        {target && (
          <div
            data-node-target={target.missing ? "missing" : "given"}
            title={target.title}
            style={{ fontSize: 11, color: target.missing ? "#8a5f00" : "#555" }}
          >
            {target.text}
          </div>
        )}

      </div>

    </div>

  );

}

export default function ProcessNode({
  id,
  data,
  selected,
}: NodeProps<Node<ProgramProcessData>>) {

  const { program, processStatuses, nodeNotices } = useProgram();

  // Drawn from the store, which renders every canvas node again at each change
  // of the program: the copy in the canvas node is refreshed only when the
  // structural key changes, which makes React Flow measure the handles again
  // (see ProgramCanvas)
  const process = program.processes.find(candidate => candidate.id === id) ?? data.process;
  const flippedOptionIds = data.flippedOptionIds;

  const isResident = program.programType === "resident";

  const status = processStatuses[process.name];

  // The backend gives UNFINISHED_BUT_RUNNABLE of a resident program as
  // UNFINISHED
  const background = getProcessNodeBackground(status);

  const optionsHandlerMode = process.optionsHandler.mode;
  const isStandard = optionsHandlerMode === "standard";
  const isTaskIndexed = optionsHandlerMode === "array" || optionsHandlerMode === "generator";
  const isManual = optionsHandlerMode === "manual";


  // Every option has a handle. The Supervisor also has its flag
  // -no-hold-fifos, which script generation writes although the program
  // model does not hold it.
  const handleOptions = isResident && process.nodeKind === "Supervisor"
    ? [...process.options, makeNoHoldFifosOption()]
    : process.options;

  const topOptions =
    handleOptions.filter(
      option => optionRow(option, flippedOptionIds) === "top"
    );


  const bottomOptions =
    handleOptions.filter(
      option => optionRow(option, flippedOptionIds) === "bottom"
    );

  // Takes an option of the process; returns "externalInput" for an external
  // input, "readOutside" for a business output that no edge leaves, which
  // something outside the program reads, or undefined. Read from the store
  // rather than from the data of the canvas node, since the edges are not
  // part of the structural key.
  function getOutsideMark(option: ProgramOption): "externalInput" | "readOutside" | undefined {
    if (!isResident) {
      return undefined;
    }
    const role = getPotentialNodeOptionRole(option, process.nodeKind);
    if (role === "externalInput") {
      return "externalInput";
    }
    if (role === "businessOutput" && !program.edges.some(edge => edge.sourceOptionId === option.id)) {
      return "readOutside";
    }
    return undefined;
  }

  // Takes an option of the process; returns where its value comes from when
  // no connection can give it, the tag of its hollow handle, or undefined
  // when it has a filled handle
  function getValueSource(option: ProgramOption): string | undefined {
    // A value source, and with it a hollow handle: in a resident program,
    // every configuration option; in a general program, an input of the
    // command line, of the process specifications or a flag, which script
    // generation writes before it looks at any connection
    if (isResident) {
      return getPotentialNodeOptionRole(option, process.nodeKind) === "configuration" ? getConfigurationSource(option) : undefined;
    }
    return option.direction === "input" ? getOptionValueSource(option) ?? undefined : undefined;
  }

  // Takes an option of the process and the row of the canvas node it is
  // drawn in; returns its handle with its label, its tag and its marks
  function renderOptionHandle(option: ProgramOption, row: "top" | "bottom") {
    const role = isResident ? getPotentialNodeOptionRole(option, process.nodeKind) : null;
    const source = getValueSource(option);
    // An option with a hollow handle takes no connection in either type of
    // program; in a resident program, only a business output and a business
    // input take one
    return (
      <OptionHandle
        key={option.id}
        option={option}
        row={row}
        isFanout={isStandard && isFanoutOption(option.label)}
        connectable={!source && (!role || role === "businessOutput" || role === "businessInput")}
        outsideMark={getOutsideMark(option)}
        valueSource={source}
      />
    );
  }

  // A resident program has no groups.
  const groupSource = isResident ? undefined : process.groupSource;

  const repeatedLabels = listRepeatedOptionLabels(process);

  const groupBorderColor = groupSource ? getGroupColor(groupSource.groupId) : null;


  const borderWidth = selected || groupBorderColor ? 2 : 1;
  const borderColor = selected ? SELECTED_NODE_COLOR : groupBorderColor ?? "#999";
  const borderStyle = isManual ? "dashed" : "solid";

  // Takes a row of the canvas node and its options; returns the row of their
  // handles, with the handles of the Supervisor wiring of that row after them
  const renderHandleRow = (row: "top" | "bottom", options: ProgramOption[]) => (
    <div
      style={{
        display: "flex",
        justifyContent: "center",
        flexWrap: "wrap",
        gap: 16,
        ...(row === "top" ? { marginBottom: 8 } : { marginTop: 8 }),
      }}
    >

      {options.map(option => renderOptionHandle(option, row))}

      {data.wiringHandles
        .filter(handle => handle.row === row)
        .map(handle => <WiringHandleView key={handle.id} handle={handle} />)}

    </div>
  );

  return (

    <div
      style={{
        minWidth: 180,
        padding: 12,
        border: `${borderWidth}px ${borderStyle} ${borderColor}`,
        // Double border signals a task-indexed options handler (array/generator),
        // which fans this process out into multiple tasks at run time.
        outline: isTaskIndexed ? `${borderWidth}px ${borderStyle} ${borderColor}` : undefined,
        outlineOffset: isTaskIndexed ? 3 : undefined,
        borderRadius: 8,
        background,
        position: "relative",
      }}
    >

      {/* Inputs, plus any output flipped here by a mutual-FIFO cycle, along the top edge */}

      {renderHandleRow("top", topOptions)}


      {isResident ? (

        <ResidentHead
          process={process}
          notices={filterNoticesOfProcess(nodeNotices, process.name)}
          status={status}
          programOptions={program.programOptions}
        />

      ) : (

        <div
          style={{
            fontWeight: "bold",
            marginBottom: groupSource ? 2 : 12,
            textAlign: "center",
          }}
        >
          {process.name}
        </div>

      )}

      {groupSource && (
        <div
          title={`Added from program "${groupSource.programName}" via "Add program"`}
          style={{
            fontSize: 10,
            color: groupBorderColor ?? undefined,
            textAlign: "center",
            marginBottom: 10,
          }}
        >
          {groupSource.programName}
        </div>
      )}

      {repeatedLabels.length > 0 && (
        <div
          title="The engine merges options with the same label into one: relabel or remove all but one of them in the inspector."
          style={{ fontSize: 10, color: "#b00020", textAlign: "center", marginBottom: 10 }}
        >
          repeated label: {repeatedLabels.join(", ")}
        </div>
      )}


      {/* Outputs, plus any input flipped here by a mutual-FIFO cycle, along the bottom edge */}

      {renderHandleRow("bottom", bottomOptions)}


    </div>

  );
}
