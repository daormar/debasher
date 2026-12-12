import type { ProgramProcess } from "./process";
import type { ProgramEdge } from "./edge";
import { stripLeadingDashes } from "./option";

// What debasher_inspect_resident prints of a node of a resident program, for
// "Show node state" (see "`debasher_inspect_resident`: what a node keeps" in
// doc/design_doc_resident.md).

export interface NodeInfo {
  runtime_class: string;
  // The durability mode of the program (see "The non-durable mode" in
  // doc/design_doc_resident.md), which says which limits are in force;
  // absent in the file of a node written before the mode existed.
  durability?: "durable" | "non-durable";
  started_at: number;
  heartbeat_interval_secs: number;
  limits: {
    input_log_max_bytes: number;
    out_backlog_max_bytes: number;
    out_backlog_fail_bytes: number;
    inbound_queue_max_bytes?: number;
  };
  // Only for a launcher node: its runs root, and PROCESS, the process that
  // it runs alone, or null when it runs the whole general program.
  launcher?: { runs_root: string; process: string | null };
  updated_at: number;
  out_backlog_bytes: Record<string, number>;
  checkpoints_skipped_since: number | null;
  age_secs: number;
  stale: boolean;
}

// The notice that a node leaves for whoever watches the program (see
// "Notices" in doc/design_doc_resident.md), as its notice file holds it.
export interface Notice {
  level: "info" | "warning";
  text: string;
  set_at: number | null;
}

// A notice with the node that left it, as the process statuses bring it:
// `task` is null but for a task of an array.
export interface NodeNotice extends Notice {
  process: string;
  task: number | null;
}

export interface NodeSummary {
  task_state: "alive" | "finished" | "down" | "not_launched";
  // The mode of the program as the node last reported it, null when it has
  // reported nothing yet.
  durability?: "durable" | "non-durable" | null;
  checkpoints: { epoch: number; written_at: number | null }[];
  capture_pos: number | null;
  halted_epoch: number | null;
  input_log: {
    bytes: number;
    max_bytes: number | null;
    segments: number;
    first_pos: number | null;
    last_pos: number | null;
    // null when the latest checkpoint is of another schema version
    to_replay: number | null;
    error?: string;
  };
  node_info: NodeInfo | null;
  notice?: Notice | null;
}

export interface PortCount {
  messages: number;
  bytes: number;
}

export interface NodeCheckpoint {
  epoch: number;
  path: string;
  written_at: number | null;
  schema_version: number | null;
  readable: boolean;
  capture_pos?: number;
  closed_ports?: string[];
  out_seq?: Record<string, number>;
  last_seq?: Record<string, number>;
  node_state?: unknown;
  channel_state?: Record<string, PortCount>;
  out_backlog?: Record<string, PortCount>;
}

// A record of the input log, or a line that ends in a newline and does not
// parse, shown in its place.
export type InputLogRecord =
  | { pos: number; port: string; type: string; seq: number | null; payload: unknown }
  | { segment: string; line: number; error: string };

export interface InputLogView {
  capture_pos: number | null;
  records: InputLogRecord[];
}

export interface BatchRun {
  pos: number;
  run: string;
  run_dir: string;
  state: "registered" | "running" | "finished" | "failed" | "stopped";
  exit_code: number | null;
}

export interface BatchRuns {
  runs_root: string;
  runs: BatchRun[];
}

export type InspectNodeCommand =
  | { command: "summary" }
  | { command: "checkpoint"; epoch: number }
  | { command: "log"; port?: string }
  | { command: "runs" };

// One line of the summary: `warning` marks what crosses a limit of the
// engine itself, never a threshold of the web UI.
export interface SummaryRow {
  label: string;
  value: string;
  warning?: boolean;
}

// Takes a number of bytes; returns it in B, KiB, MiB or GiB.
export function formatBytes(bytes: number): string {
  const units = ["B", "KiB", "MiB", "GiB"];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return unit === 0 ? `${bytes} B` : `${value.toFixed(1)} ${units[unit]}`;
}

// Takes seconds since the epoch, or null; returns the local time, or
// "unknown".
export function formatTime(epochSecs: number | null): string {
  return epochSecs === null ? "unknown" : new Date(epochSecs * 1000).toLocaleString();
}

const TASK_STATE_TEXT: Record<NodeSummary["task_state"], string> = {
  alive: "alive",
  finished: "finished",
  down: "down",
  not_launched: "not launched",
};

// Takes the node info file and whether the node is durable; returns the row
// of the outbound backlog, with the limits in force.
function buildOutboundBacklogRows(info: NodeInfo, durable: boolean): SummaryRow[] {
  const { out_backlog_max_bytes: max, out_backlog_fail_bytes: fail } = info.limits;
  const ports = Object.entries(info.out_backlog_bytes);
  const total = ports.reduce((sum, [, bytes]) => sum + bytes, 0);
  const perPort = ports.map(([port, bytes]) => `${port}: ${formatBytes(bytes)}`).join(", ");
  // Only a durable node skips a checkpoint over OUT_BACKLOG_MAX_BYTES
  return [
    {
      label: "Outbound backlog",
      value: durable
        ? `${formatBytes(total)}${perPort ? ` (${perPort})` : ""}; checkpoints are skipped above ` +
          `${formatBytes(max)}, the node fails above ${formatBytes(fail)}`
        : `${formatBytes(total)}${perPort ? ` (${perPort})` : ""}; the node fails above ${formatBytes(fail)}`,
      warning: durable && total > max,
    },
  ];
}

// Takes the node info file (or null), whether the task is alive and whether
// the node is durable; returns the rows of the summary that come from the
// file. The file is that of the latest incarnation: stale by nature in a node
// that is not alive, it warns only in one that is (one still replaying its
// input log, or one that runs but does not tick: suspended, kept off the
// CPU, or inside a call that keeps the GIL).
function buildNodeInfoRows(info: NodeInfo | null, alive: boolean, durable: boolean): SummaryRow[] {
  if (info === null) {
    return [{
      label: "Node info",
      value: "never written: the node has not started its threads yet, or it could not write the file (see the warning in its scheduler output)",
    }];
  }
  const rows: SummaryRow[] = [
    { label: "Incarnation started", value: formatTime(info.started_at) },
    {
      label: "Latest heartbeat tick",
      value: info.stale && alive
        ? `${formatTime(info.updated_at)}, ${Math.round(info.age_secs)} s ago: older than two ` +
          `heartbeat intervals, so the node ${durable ? "is still replaying its input log, or " : ""}runs but does ` +
          "not tick (suspended, kept off the CPU, or inside a call that keeps the GIL)"
        : `${formatTime(info.updated_at)}, ${Math.round(info.age_secs)} s ago`,
      warning: info.stale && alive,
    },
    ...buildOutboundBacklogRows(info, durable),
  ];
  if (!durable && info.limits.inbound_queue_max_bytes !== undefined) {
    rows.push({
      label: "Inbound queue bound",
      value: `the readers wait above ${formatBytes(info.limits.inbound_queue_max_bytes)} read and not yet processed`,
    });
  }
  if (durable && info.checkpoints_skipped_since !== null) {
    rows.push({
      label: "Checkpoints skipped",
      value: `none written since epoch ${info.checkpoints_skipped_since}, because of the size of the outbound backlog`,
      warning: true,
    });
  }
  return rows;
}

// Takes the summary of a durable node; returns the row of its input log,
// against its cap.
function buildInputLogRow(summary: NodeSummary): SummaryRow {
  const log = summary.input_log;
  const cap = log.max_bytes === null
    ? ""
    : ` of ${formatBytes(log.max_bytes)} (${Math.floor((100 * log.bytes) / log.max_bytes)}%)`;
  const positions = log.first_pos === null ? "no records" : `records ${log.first_pos} to ${log.last_pos}`;
  return {
    label: "Input log",
    value: log.error
      ? `${formatBytes(log.bytes)}${cap}; ${log.error}`
      : `${formatBytes(log.bytes)}${cap}, ${log.segments} segment${log.segments === 1 ? "" : "s"}, ${positions}`,
    warning: Boolean(log.error) || (log.max_bytes !== null && log.bytes >= log.max_bytes),
  };
}

// Takes the summary of a node and whether the program is durable; returns
// true when the node runs in a durable program: as its node info file says,
// or as the program says when the node has written none yet.
export function isSummaryDurable(summary: NodeSummary, programDurable = true): boolean {
  const reported = summary.durability ?? summary.node_info?.durability;
  return reported ? reported !== "non-durable" : programDurable;
}

// The row of the mode of a node of a non-durable program, which keeps none of
// what the rows of a durable node show.
const NON_DURABLE_ROW: SummaryRow = {
  label: "Durability",
  value: "non-durable: the node keeps no checkpoints and no input log, takes part in no " +
    "round, and starts again with its initial state after a crash or a stop",
};

// Takes the summary of a node; returns the row of its notice, or of none.
function buildNoticeRow(summary: NodeSummary): SummaryRow {
  return {
    label: "Notice",
    value: summary.notice
      ? `${summary.notice.level}: ${summary.notice.text} (set ${formatTime(summary.notice.set_at)})`
      : "none",
  };
}

// Takes the summary of a durable node; returns the row of its latest retained
// checkpoint, or of none yet.
function buildLatestCheckpointRow(summary: NodeSummary): SummaryRow {
  const latest = summary.checkpoints.at(-1);
  return {
    label: "Latest checkpoint",
    value: latest
      ? `epoch ${latest.epoch}, written ${formatTime(latest.written_at)} (${summary.checkpoints.length} retained)`
      : "none yet",
  };
}

// Takes the summary of a durable node; returns the row of the records that a
// relaunch now would replay.
function buildReplayRow(summary: NodeSummary): SummaryRow {
  const toReplay = summary.input_log.to_replay;
  return {
    label: "To replay",
    // No count when the latest checkpoint is of another schema version
    value: toReplay === null
      ? "none: the latest checkpoint is of another schema version, on which the node does not start"
      : `${toReplay} record${toReplay === 1 ? "" : "s"} above the latest checkpoint, which a relaunch now would go through`,
  };
}

// Takes the summary of a node and whether the program is durable; returns
// its rows, in the order in which "Show node state" lists them.
export function buildSummaryRows(summary: NodeSummary, programDurable = true): SummaryRow[] {
  const durable = isSummaryDurable(summary, programDurable);
  const alive = summary.task_state === "alive";
  const taskRow = { label: "Task", value: TASK_STATE_TEXT[summary.task_state], warning: summary.task_state === "down" };

  // A non-durable node: the task, the mode said instead of the rows about
  // checkpoints and the input log, what the node reports, its notice
  if (!durable) {
    return [taskRow, NON_DURABLE_ROW, ...buildNodeInfoRows(summary.node_info, alive, false), buildNoticeRow(summary)];
  }

  // A durable node: the task, what the node reports, its latest checkpoint,
  // the round it halted at, its input log, its notice, what a relaunch would
  // replay
  return [
    taskRow,
    ...buildNodeInfoRows(summary.node_info, alive, true),
    buildLatestCheckpointRow(summary),
    { label: "Halted", value: summary.halted_epoch === null ? "no" : `at epoch ${summary.halted_epoch}` },
    buildInputLogRow(summary),
    buildNoticeRow(summary),
    buildReplayRow(summary),
  ];
}

// Takes a process and the edges of its program; returns the input ports of
// its node that the model knows, by the names under which its input log
// records them: its external inputs and its connected inputs, named without
// their leading dashes. The control port of an initiator is not
// in the model (see "The canvas of a resident program"), and shows among
// the ports of the records read.
export function listInputPorts(process: ProgramProcess, edges: ProgramEdge[]): string[] {
  return process.options
    .filter(option =>
      option.direction === "input" &&
      (option.fifoTag === "external" || edges.some(edge => edge.targetOptionId === option.id))
    )
    // Every leading dash off, as the runtime names a port after its option
    .map(option => stripLeadingDashes(option.label));
}

// Takes a process of a resident program; returns true when "Show node state"
// is offered on it: on every node but the Supervisor, which keeps no node
// state. The action is enabled once the node has been launched (see
// wasLaunched), whatever the run phase, since a stopped node keeps what it
// held.
export function offersShowNodeState(process: ProgramProcess): boolean {
  return process.nodeKind !== "Supervisor";
}

// Takes the process status of a node; returns true when it has been
// launched.
export function wasLaunched(status: string | undefined): boolean {
  return status !== undefined && status !== "TO-DO";
}

// Takes a process of a resident program; returns true when "Show batch runs"
// is offered on it: on a launcher node, enabled, as "Show node state", once
// the node has been launched.
export function offersShowBatchRuns(process: ProgramProcess): boolean {
  return process.nodeKind === "ProgramLauncher";
}

const BATCH_RUN_STATE_TEXT: Record<BatchRun["state"], string> = {
  registered: "registered",
  running: "running",
  finished: "finished",
  failed: "failed",
  stopped: "stopped before it ended",
};

// Takes a batch run; returns its state as the list shows it.
export function formatBatchRunState(run: BatchRun): string {
  return run.state === "failed" && run.exit_code !== null
    ? `failed with exit code ${run.exit_code}`
    : BATCH_RUN_STATE_TEXT[run.state];
}

// How many notices of the tasks of one process the tooltip of its mark lists.
export const NOTICES_IN_TOOLTIP = 10;

// Takes the notices of a program and the name of a process; returns those of
// its tasks.
export function filterNoticesOfProcess(notices: NodeNotice[], processName: string): NodeNotice[] {
  return notices.filter(notice => notice.process === processName);
}

// Takes the notices of the tasks of a process; returns the level of the mark
// of its canvas node, the highest among them, or null without any.
export function getNoticeMarkLevel(notices: NodeNotice[]): Notice["level"] | null {
  if (notices.length === 0) {
    return null;
  }
  return notices.some(notice => notice.level === "warning") ? "warning" : "info";
}

// Takes the notices of the tasks of a process; returns the tooltip of its
// mark: the text of the notice, or, for the tasks of an array, each with its
// task index, as many as NOTICES_IN_TOOLTIP.
export function formatNoticeTooltip(notices: NodeNotice[]): string {
  const lines = notices
    .slice(0, NOTICES_IN_TOOLTIP)
    .map(notice => (notice.task === null ? notice.text : `task ${notice.task}: ${notice.text}`));
  if (notices.length > NOTICES_IN_TOOLTIP) {
    lines.push(`and ${notices.length - NOTICES_IN_TOOLTIP} more`);
  }
  return lines.join("\n");
}
