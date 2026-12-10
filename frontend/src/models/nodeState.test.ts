import { describe, expect, it } from "vitest";
import type { ProgramOption } from "./option";
import type { ProgramProcess } from "./process";
import {
  NOTICES_IN_TOOLTIP,
  formatBatchRunState,
  formatBytes,
  listInputPorts,
  getNoticeMarkLevel,
  filterNoticesOfProcess,
  formatNoticeTooltip,
  offersShowBatchRuns,
  offersShowNodeState,
  isSummaryDurable,
  buildSummaryRows,
  wasLaunched,
  type BatchRun,
  type NodeNotice,
  type NodeInfo,
  type NodeSummary,
} from "./nodeState";

function option(label: string, fields: Partial<ProgramOption> = {}): ProgramOption {
  return {
    id: label,
    label,
    direction: label.startsWith("-out") ? "output" : "input",
    dataType: "string",
    channel: "none",
    mirror: false,
    description: "",
    value: "",
    commandLine: false,
    mandatory: false,
    fromProcessSpec: false,
    ...fields,
  };
}

function process(options: ProgramOption[], fields: Partial<ProgramProcess> = {}): ProgramProcess {
  return { name: "Accumulate", nodeKind: "FBPProcess", options, ...fields } as ProgramProcess;
}

const MiB = 1024 * 1024;

function nodeInfo(fields: Partial<NodeInfo> = {}): NodeInfo {
  return {
    runtime_class: "FBPProcess",
    started_at: 1790000000,
    heartbeat_interval_secs: 5,
    limits: { input_log_max_bytes: 100 * MiB, out_backlog_max_bytes: 8 * MiB, out_backlog_fail_bytes: 64 * MiB },
    updated_at: 1790000100,
    out_backlog_bytes: {},
    checkpoints_skipped_since: null,
    age_secs: 2,
    stale: false,
    ...fields,
  };
}

function summary(fields: Partial<NodeSummary> = {}): NodeSummary {
  return {
    task_state: "alive",
    checkpoints: [{ epoch: 7, written_at: 1790000050 }],
    capture_pos: 4,
    halted_epoch: null,
    input_log: { bytes: 342, max_bytes: 100 * MiB, segments: 1, first_pos: 1, last_pos: 6, to_replay: 2 },
    node_info: nodeInfo(),
    ...fields,
  };
}

function warnings(s: NodeSummary): string[] {
  return buildSummaryRows(s).filter(row => row.warning).map(row => row.label);
}

describe("buildSummaryRows", () => {
  it("warns of nothing in a node that runs well", () => {
    expect(warnings(summary())).toEqual([]);
  });

  it("warns of a node that is down", () => {
    expect(warnings(summary({ task_state: "down" }))).toEqual(["Task"]);
  });

  it("warns of a stale node info file only in a node that is alive", () => {
    const stale = nodeInfo({ stale: true });
    expect(warnings(summary({ node_info: stale }))).toEqual(["Latest heartbeat tick"]);
    const tick = buildSummaryRows(summary({ node_info: stale })).find(row => row.label === "Latest heartbeat tick");
    expect(tick?.value).toMatch(/runs but does not tick/);
    expect(warnings(summary({ task_state: "finished", node_info: stale }))).toEqual([]);
  });

  it("warns once the outbound backlog is over the limit above which checkpoints are skipped", () => {
    const over = nodeInfo({ out_backlog_bytes: { outsum: 9 * MiB }, checkpoints_skipped_since: 7 });
    expect(warnings(summary({ node_info: over }))).toEqual(["Outbound backlog", "Checkpoints skipped"]);
    expect(warnings(summary({ node_info: nodeInfo({ out_backlog_bytes: { outsum: 8 * MiB } }) }))).toEqual([]);
  });

  it("warns of an input log at its cap, never below it", () => {
    const log = summary().input_log;
    expect(warnings(summary({ input_log: { ...log, bytes: 100 * MiB } }))).toEqual(["Input log"]);
    expect(warnings(summary({ input_log: { ...log, bytes: 99 * MiB } }))).toEqual([]);
  });

  it("says what a node without checkpoints or node info file has not done yet", () => {
    const rows = buildSummaryRows(summary({ checkpoints: [], node_info: null }));
    expect(rows.find(row => row.label === "Latest checkpoint")?.value).toBe("none yet");
    expect(rows.find(row => row.label === "Node info")?.value).toMatch(/never written/);
  });

  it("lists the rows of a durable node in their order, what the node reports after the task", () => {
    const labels = buildSummaryRows(summary()).map(row => row.label);
    const own = ["Task", "Latest checkpoint", "Halted", "Input log", "Notice", "To replay"];

    expect(labels.filter(label => own.includes(label))).toEqual(own);
    expect(labels[0]).toBe("Task");
    expect(labels.indexOf("Latest heartbeat tick")).toBeLessThan(labels.indexOf("Latest checkpoint"));
  });

  it("counts the records that a relaunch would go through, none on a checkpoint of another schema", () => {
    expect(buildSummaryRows(summary()).find(row => row.label === "To replay")?.value).toMatch(/^2 records /);
    const one = summary({ input_log: { ...summary().input_log, to_replay: 1 } });
    expect(buildSummaryRows(one).find(row => row.label === "To replay")?.value).toMatch(/^1 record above/);
    const log = summary().input_log;
    const rows = buildSummaryRows(summary({ input_log: { ...log, to_replay: null } }));
    expect(rows.find(row => row.label === "To replay")?.value).toMatch(/^none: .*another schema version/);
  });
});

describe("listInputPorts", () => {
  it("names the external and the connected inputs without their dash", () => {
    const node = process([
      option("-numbers", { channel: "fifo", fifoTag: "external" }),
      option("-inf"),
      option("-threshold"),
      option("-outsum", { channel: "fifo" }),
      option("--extra", { channel: "fifo", fifoTag: "external" }),
    ]);
    const edges = [{ id: "e", sourceProcessId: "P", sourceOptionId: "-outf", targetProcessId: "Accumulate", targetOptionId: "-inf" }];

    // A label of two dashes loses both, as the runtime names the port
    expect(listInputPorts(node, edges)).toEqual(["numbers", "inf", "extra"]);
  });
});

describe("Show node state", () => {
  it("is offered on every node but the Supervisor", () => {
    expect(offersShowNodeState(process([]))).toBe(true);
    expect(offersShowNodeState(process([], { nodeKind: "Supervisor" }))).toBe(false);
  });

  it("is enabled once the node has been launched, whatever its status since", () => {
    expect(wasLaunched(undefined)).toBe(false);
    expect(wasLaunched("TO-DO")).toBe(false);
    expect(["IN-PROGRESS", "FINISHED", "UNFINISHED"].every(wasLaunched)).toBe(true);
  });
});

describe("formatBytes", () => {
  it("keeps bytes whole and gives larger sizes one decimal", () => {
    expect(formatBytes(342)).toBe("342 B");
    expect(formatBytes(8 * MiB)).toBe("8.0 MiB");
  });
});

describe("Show batch runs", () => {
  it("is offered on a launcher node only", () => {
    expect(offersShowBatchRuns(process([], { nodeKind: "ProgramLauncher" }))).toBe(true);
    expect(offersShowBatchRuns(process([]))).toBe(false);
    expect(offersShowBatchRuns(process([], { nodeKind: "Supervisor" }))).toBe(false);
  });

  it("gives the exit code of a batch run that failed", () => {
    const run = (state: BatchRun["state"], exit_code: number | null): BatchRun =>
      ({ pos: 1, run: "r1", run_dir: "/runs/r1", state, exit_code });
    expect(formatBatchRunState(run("failed", 3))).toBe("failed with exit code 3");
    expect(formatBatchRunState(run("finished", 0))).toBe("finished");
    expect(formatBatchRunState(run("stopped", null))).toBe("stopped before it ended");
  });
});

describe("the notices of the nodes", () => {
  const notice = (process: string, task: number | null, level: "info" | "warning", text: string): NodeNotice =>
    ({ process, task, level, text, set_at: 1 });

  it("gives the mark the highest level among the tasks of a process", () => {
    expect(getNoticeMarkLevel([])).toBeNull();
    expect(getNoticeMarkLevel([notice("w", 0, "info", "a")])).toBe("info");
    expect(getNoticeMarkLevel([notice("w", 0, "info", "a"), notice("w", 1, "warning", "b")])).toBe("warning");
  });

  it("keeps the notices of one process", () => {
    const all = [notice("Report", null, "info", "a"), notice("Launch", null, "warning", "b")];
    expect(filterNoticesOfProcess(all, "Launch").map(n => n.text)).toEqual(["b"]);
  });

  it("lists the notices of the tasks, each with its index, up to a limit", () => {
    expect(formatNoticeTooltip([notice("Report", null, "warning", "1 batch run(s) failed")]))
      .toBe("1 batch run(s) failed");
    expect(formatNoticeTooltip([notice("w", 0, "info", "a"), notice("w", 3, "info", "b")])).toBe("task 0: a\ntask 3: b");
    const many = Array.from({ length: NOTICES_IN_TOOLTIP + 2 }, (_, i) => notice("w", i, "info", "x"));
    expect(formatNoticeTooltip(many).split("\n").at(-1)).toBe("and 2 more");
  });

  it("shows the notice in the summary of a node", () => {
    const rows = buildSummaryRows(summary({ notice: { level: "warning", text: "missing", set_at: null } }));
    expect(rows.find(row => row.label === "Notice")?.value).toBe("warning: missing (set unknown)");
    expect(buildSummaryRows(summary()).find(row => row.label === "Notice")?.value).toBe("none");
  });
});

describe("the summary of a node of a non-durable program", () => {
  const nonDurableInfo = nodeInfo({
    durability: "non-durable",
    limits: { input_log_max_bytes: 100 * MiB, out_backlog_max_bytes: 8 * MiB, out_backlog_fail_bytes: 64 * MiB, inbound_queue_max_bytes: 50 * MiB },
    out_backlog_bytes: { outf: 9 * MiB },
  });

  it("says the mode and leaves out the checkpoints, the halt, the input log and the replay", () => {
    const rows = buildSummaryRows(summary({ durability: "non-durable", checkpoints: [], node_info: nonDurableInfo }));
    const labels = rows.map(row => row.label);
    expect(labels).toEqual(["Task", "Durability", "Incarnation started", "Latest heartbeat tick", "Outbound backlog", "Inbound queue bound", "Notice"]);
    expect(rows.find(row => row.label === "Durability")!.value).toMatch(/no checkpoints and no input log/);
    expect(rows.find(row => row.label === "Inbound queue bound")!.value).toMatch(/50\.0 MiB/);
  });

  it("warns of the outbound backlog only at the limit of a durable node", () => {
    const backlog = buildSummaryRows(summary({ durability: "non-durable", node_info: nonDurableInfo })).find(row => row.label === "Outbound backlog")!;
    expect(backlog.value).not.toMatch(/checkpoints are skipped/);
    expect(backlog.warning).toBeFalsy();
    expect(warnings(summary({ node_info: nodeInfo({ out_backlog_bytes: { outf: 9 * MiB } }) }))).toContain("Outbound backlog");
  });

  it("takes the mode from what the node reported, and from the program when it reported nothing", () => {
    expect(isSummaryDurable(summary({ durability: "non-durable" }), true)).toBe(false);
    expect(isSummaryDurable(summary({ node_info: nonDurableInfo }), true)).toBe(false);
    expect(isSummaryDurable(summary({ durability: "durable" }), false)).toBe(true);
    expect(isSummaryDurable(summary({ node_info: null }), false)).toBe(false);
    expect(buildSummaryRows(summary({ node_info: null, checkpoints: [] }), false).map(row => row.label)).toContain("Durability");
    expect(buildSummaryRows(summary(), true).map(row => row.label)).toContain("Latest checkpoint");
  });
});
