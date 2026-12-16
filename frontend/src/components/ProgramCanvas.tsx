import { useState, useEffect, useCallback, useMemo, useRef } from "react";
import {
  ReactFlow,
  Background,
  Controls,
  MiniMap,
  Panel,
  applyNodeChanges,
  applyEdgeChanges,
  type NodeChange,
  type EdgeChange,
  type Connection,
  type Edge,
  type Node,
} from "@xyflow/react";

import type { ProgramProcessData } from "../adapters/reactFlowAdapter";
import type { ProgramProcess } from "../models/process";
import type { ProgramOption, FanoutFamily, OptionChannel } from "../models/option";
import { getDeliveryChannel } from "../models/dataTypes";
import { expandFanoutOptions } from "../models/fanoutExpansion";
import { RUN_LOG_NAME, showsGeneralIndicator } from "../models/generalRun";
import { hasSupervisor } from "../models/node";
import { offersShowBatchRuns, offersShowNodeState, wasLaunched } from "../models/nodeState";
import {
  describeRelaunchOutcome,
  buildRestartNodeWarning,
  restartsWithBothEnds,
  hasStoppedInOrder,
  isDurable,
} from "../models/residentRun";
import {
  getProcessOpts,
  getProcessResolvedOptions,
  getProcessSchedOut,
  getProcessStdout,
  getProcessTasks,
  inspectPath,
  formatPathInspection,
  wasLaunchedWithNoHoldFifos,
  relaunchNode,
  restartNode,
  type RelaunchResult,
  stopProcess,
} from "../api/executionApi";

import { useProgram } from "../store/ProgramContext";
import {
  convertProgramToReactFlowNodes,
  mergeCanvasNodes,
  convertProgramToReactFlowEdges,
  convertConnectionToProgramEdge,
  isValidProgramConnection,
  computeCanvasStructuralKey,
  deriveSupervisorWiring,
} from "../adapters/reactFlowAdapter";
import { computeFlippedOptionIds } from "../models/optionLayout";
import Dialog, { DialogButtons } from "./Dialog";
import ProcessNode from "./ProcessNode";
import FanoutEdge from "./FanoutEdge";
import BackEdge from "./BackEdge";
import SelfLoopEdge from "./SelfLoopEdge";
import LabelEdge from "./LabelEdge";
import { LabelEdgeFocusContext } from "./labelEdgeFocus";
import type { LabelEdgeFocus, LabelEdgeHover } from "./labelEdgeFocus";
import EdgeContextMenu from "./EdgeContextMenu";
import { describeSourceStub, listEdgeDisplayActions } from "../models/edgeDisplay";
import { getNodeActions } from "../models/nodeActions";
import type { EdgeDisplayAction } from "../models/edgeDisplay";
import ConfirmDialog from "./ConfirmDialog";
import ResidentRunIndicator from "./ResidentRunIndicator";
import RunStatusIndicator from "./RunStatusIndicator";
import { useDismissal } from "./useDismissal";
import ClaudeTerminalMini from "./ClaudeTerminalMini";
import ProcessContextMenu, {
  isProcessAction,
  type ProcessAction,
  type ProcessMenuAction,
  type TaskAction,
  type ProcessOutputKind,
  type ResidentInspection,
} from "./ProcessContextMenu";
import ProcessTaskPicker from "./ProcessTaskPicker";
import CommandOutputModal from "./CommandOutputModal";
import NodeStateModal from "./NodeStateModal";
import BatchRunsModal from "./BatchRunsModal";
import ProcessIOModal from "./ProcessIOModal";
import FifoWatchModal from "./FifoWatchModal";
import ProgramFilesPanel from "./ProgramFilesPanel";
import type { OpenFileRequest } from "./ProgramFilesPanel";
import AddTestDialog from "./AddTestDialog";
import { offersAddTest } from "../models/testSkeleton";
import CanvasLegend from "./CanvasLegend";

const OUTPUT_KIND_LABEL: Record<ProcessOutputKind, string> = {
  opts: "options",
  stdout: "stdout",
  "sched-out": "scheduler output",
};

// Also covers "io" ("Show inputs and outputs"), which the plain output
// kinds above don't, used for the task picker's label, shared by both
// flows.
const MENU_ACTION_LABEL: Record<ProcessMenuAction, string> = {
  ...OUTPUT_KIND_LABEL,
  io: "inputs and outputs",
  "watch-fifo": "mirrored fifo output",
  "node-state": "node state",
  "batch-runs": "batch runs",
  stop: "process stop",
  restart: "node restart",
  relaunch: "node relaunch",
};

// The run indicators sit at the bottom right, just left of the
// minimap: its panel margin (15px) plus its default width (200px) plus
// a small gap, so they cover neither the minimap nor the legend that
// grows down from the top right.
const RUN_INDICATOR_PANEL_STYLE = { marginRight: 15 + 200 + 8 };

// The mini window of a hidden Claude Code terminal sits in the bottom left
// corner, to the right of the controls (their margin, 15px, and their width).
const CLAUDE_MINI_PANEL_STYLE = { marginLeft: 15 + 26 + 8 };

// The legend in the top right corner stops above the minimap in the bottom
// right one: the canvas less the margin of its own panel (15px), the margin
// of the minimap panel (15px) and its default height (150px), and a small
// gap. A legend taller than that scrolls inside (see CanvasLegend).
const LEGEND_PANEL_STYLE = {
  maxHeight: `calc(100% - ${15 + 15 + 150 + 8}px)`,
  display: "flex",
  flexDirection: "column" as const,
};

// The program files card in the top left corner keeps its own height
// (see ProgramFilesPanel) while the canvas has room for it, and shrinks to
// the canvas less the margins of its panel (15px above and below) when the
// canvas is shorter, as when the Claude Code terminal takes the bottom of
// the window.
const FILES_PANEL_STYLE = {
  maxHeight: "calc(100% - 30px)",
  display: "flex",
  flexDirection: "column" as const,
};

export default function ProgramCanvas() {
  const {
    program,
    selectedProcess,
    selectProcess,
    moveProcess,
    removeFromCanvas,
    connect,
    setEdgeDisplay,
    runPhase,
    runOutput,
    runEndSeen,
    runStoppedByTab,
    runLaunchedByTab,
    isRunInProgress,
    processStatuses,
    residentPhase,
    diskLoads,
    programOfRun,
  } = useProgram();

  const isResident = program.programType === "resident";

  const inOrder = hasStoppedInOrder(processStatuses);

  // What the indicator of the run shows: its Hide button hides it until that
  // changes, since what it shows is then new
  const indicatorShows = isResident ? describeResidentIndicator(residentPhase, inOrder) : runPhase;

  const [indicatorDismissed, dismissIndicator] =
    useDismissal(indicatorShows);

  // Whether the Supervisor wiring of a resident program is shown. It belongs
  // to the tab, like the selection, and is not saved.
  const [showWiring, setShowWiring] = useState(false);

  // "Business" nodes: recalculated whenever program changes.
  const nodes = useMemo(
    () => convertProgramToReactFlowNodes(program, showWiring),
    [program, showWiring]
  );

  // The edges of the Supervisor wiring, read only, come after those of the
  // program, derived from it as its handles are.
  const edges = useMemo(
    () => [
      ...convertProgramToReactFlowEdges(program),
      ...(showWiring ? deriveSupervisorWiring(program).edges : []),
    ],
    [program, showWiring]
  );

  const nodeTypes = useMemo(
    () => ({
      program: ProcessNode,
    }),
    []
  );

  const edgeTypes = useMemo(
    () => ({
      fanout: FanoutEdge,
      backedge: BackEdge,
      selfloop: SelfLoopEdge,
      label: LabelEdge,
    }),
    []
  );

  // The stub of a label edge under the pointer, and the selected process,
  // which decide the ghost lines that label edges draw (see LabelEdge).
  const [labelEdgeHover, setLabelEdgeHover] = useState<LabelEdgeHover>(null);

  const selectedProcessId = selectedProcess?.id ?? null;

  const labelEdgeFocus = useMemo<LabelEdgeFocus>(
    () => ({ hover: labelEdgeHover, setHover: setLabelEdgeHover, selectedProcessId }),
    [labelEdgeHover, selectedProcessId]
  );

  // "React Flow" nodes: the local copy that stays in sync frame by
  // frame during dragging, via applyNodeChanges.
  const [localNodes, setLocalNodes] = useState(nodes);

  // What decides the handles of the canvas nodes, which the canvas library
  // measures again only on a refresh of the list (see
  // computeCanvasStructuralKey).
  const structuralKey = useMemo(
    () => computeCanvasStructuralKey(program, showWiring),
    [program, showWiring]
  );

  // Fingerprint of which options are currently rendered with a flipped
  // handle (see computeFlippedOptionIds), this is position-dependent
  // (it can change when a process is dragged past a FIFO partner it
  // forms a cycle with), unlike structuralKey above, so it's tracked
  // separately rather than folded into it. As a memoized string,
  // equal values across consecutive drag frames are ===-equal, so this
  // only changes on the rare frame a pair's relative order actually
  // flips, it doesn't reintroduce per-frame resyncing below.
  const flipFingerprint = useMemo(
    () => [...computeFlippedOptionIds(program)].sort().join(","),
    [program]
  );

  // The count of loads from the home directory that the canvas has drawn.
  const drawnDiskLoadsRef = useRef(diskLoads);

  // Syncs localNodes with program on structural changes or a handle
  // flip, always preserving the position React Flow already has (so we
  // don't overwrite it mid-drag), except after the program was loaded
  // again from its home directory, whose positions are those that someone
  // else saved, a process moved included.
  useEffect(() => {
    const fromDisk = diskLoads !== drawnDiskLoadsRef.current;
    drawnDiskLoadsRef.current = diskLoads;
    setLocalNodes(current => mergeCanvasNodes(current, nodes, fromDisk));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [structuralKey, flipFingerprint, diskLoads]);

  // "React Flow" edges: kept in a local copy so that selection
  // changes (needed for delete-key handling) round-trip through
  // onEdgesChange instead of being silently dropped, since `edges`
  // is otherwise a controlled prop with no change handler.
  const [localEdges, setLocalEdges] = useState(edges);

  // Resyncs localEdges whenever the edges derived from the program change,
  // which is at any change of the program, a move of a process included, and
  // discards the selection of an edge: a drag already selects its node, and
  // React Flow then unselects every edge itself.
  useEffect(() => {
    setLocalEdges(edges);
  }, [edges]);

  // Takes the changes that React Flow makes to its canvas nodes (a move, a
  // selection); applies them at once to the list it draws, writes each new
  // position into the store, and makes a node selected by a drag the
  // selected process
  const onNodesChange = useCallback(
     (changes: NodeChange<Node<ProgramProcessData>>[]) => {
      // 1. Update the array React Flow needs, right away.
      setLocalNodes(current => applyNodeChanges(changes, current));

      // 2. Write each position into the program, on every frame of a drag.
      changes.forEach(change => {
        if (change.type === "position" && change.position) {
          moveProcess(change.id, change.position);
        } else if (change.type === "select" && change.selected) {
          // Dragging a node selects it in React Flow (selectNodesOnDrag)
          // without firing onNodeClick, so mirror that into app state here.
          selectProcess(change.id);
        }
      });
    },
    [moveProcess, selectProcess]
  );

  // Takes a connection drawn between two handles; adds the edge it stands
  // for to the program, when the connection has both ends
  const onConnect = useCallback(
    (connection: Connection) => {
      const edge = convertConnectionToProgramEdge(connection);
      if (edge) {
        connect(edge);
      }
    },
    [connect]
  );

  // Takes a connection being drawn; returns true when the rules of the
  // connections allow it (see isValidProgramConnection), so that React Flow
  // accepts or refuses it as the user drags
  const isValidConnection = useCallback(
    (connection: Connection | Edge) =>
      isValidProgramConnection(program, connection),
    [program]
  );

  // Takes the changes that React Flow makes to its edges (a selection);
  // applies them to the list it draws. The program does not hold the
  // selection; a removal goes through onBeforeDelete
  const onEdgesChange = useCallback(
    (changes: EdgeChange<Edge>[]) => {
      setLocalEdges(current => applyEdgeChanges(changes, current));
    },
    []
  );

  // Takes the processes and edges that React Flow is about to remove; removes
  // them from the program and returns whether React Flow may remove them from
  // its own copy. Asked before React Flow removes anything, so the processes
  // and edges deleted together get a single confirmation for the groups they
  // touch, and stay on the canvas when the user declines.
  const onBeforeDelete = useCallback(
    async ({ nodes, edges }: { nodes: Node<ProgramProcessData>[]; edges: Edge[] }) =>
      removeFromCanvas(nodes.map(node => node.id), edges.map(edge => edge.id)),
    [removeFromCanvas]
  );

  // Takes a click on a canvas node; makes its process the selected one
  const onNodeClick = useCallback(
    (_event: React.MouseEvent, node: { id: string }) => {
      selectProcess(node.id);
    },
    [selectProcess]
  );

  // On a click on the empty canvas, selects no process
  const onPaneClick = useCallback(() => {
    selectProcess(null);
  }, [selectProcess]);

  // Right-click menu of an edge of the program, see EdgeContextMenu. The
  // edges of the Supervisor wiring are not in the program and have none.
  const [edgeContextMenu, setEdgeContextMenu] =
    useState<{ actions: EdgeDisplayAction[]; x: number; y: number } | null>(null);

  // Takes a right click on an edge; opens its menu of ways to draw edges (see
  // listEdgeDisplayActions), with only the entries for the whole output when
  // the click fell on a source stub shared by several label edges
  const onEdgeContextMenu = useCallback(
    (event: React.MouseEvent, edge: Edge) => {
      event.preventDefault();
      // The source stub of a label edge stands for every label edge of its
      // output when it names more than one target
      const fromSourceStub =
        event.target instanceof Element &&
        !!event.target.closest('[data-label-edge-end="source"]');
      const sourceStub = (edge.data as { sourceStub?: { targetTexts: string[] } } | undefined)?.sourceStub;
      const actions = listEdgeDisplayActions(
        program,
        edge.id,
        fromSourceStub && sourceStub !== undefined && describeSourceStub(sourceStub).isShared
      );
      if (actions.length > 0) {
        setEdgeContextMenu({ actions, x: event.clientX, y: event.clientY });
      }
    },
    [program]
  );

  // Right-click "Inspect execution" menu, see ProcessContextMenu.
  const [processContextMenu, setProcessContextMenu] =
    useState<{ process: ProgramProcess; x: number; y: number } | null>(null);

  // The file that the program files panel is asked to open, after "Add test"
  const [filesPanelRequest, setFilesPanelRequest] =
    useState<OpenFileRequest | null>(null);

  // The process whose "Add test" dialog is open
  const [addTestOf, setAddTestOf] =
    useState<ProgramProcess | null>(null);

  const [isProcessOutputPending, setProcessOutputPending] =
    useState(false);

  const [processCommandOutput, setProcessCommandOutput] =
    useState<{ title: string; message?: string; output: string } | null>(null);

  // "Restart node" waiting for the user's confirmation, with its warning.
  const [restartConfirm, setRestartConfirm] =
    useState<{ process: ProgramProcess; warning: string[] } | null>(null);

  // Set instead of fetching straight away whenever the process ran as
  // more than one task (see ProcessTaskPicker), populated only after
  // getProcessTasks comes back with more than one index.
  const [processTaskPicker, setProcessTaskPicker] =
    useState<{ process: ProgramProcess; action: TaskAction; taskIndices: number[] } | null>(null);

  const [isTaskPickerPending, setTaskPickerPending] =
    useState(false);

  const [taskPickerError, setTaskPickerError] =
    useState<string | null>(null);

  // "Show inputs and outputs", a structured modal (ProcessIOModal)
  // rather than a plain-text CommandOutputModal.
  const [processIO, setProcessIO] = useState<{
    processName: string;
    options: ProgramOption[];
    resolvedValues: Record<string, string>;
    families: FanoutFamily[];
    deliveryChannels: Map<string, OptionChannel>;
  } | null>(null);

  // The second-level "View" modal a ProcessIOModal option's path
  // button opens (a file's content, or a directory's listing), kept
  // separate from processCommandOutput so it stacks on top of
  // processIO instead of replacing it.
  const [pathContent, setPathContent] =
    useState<{ title: string; output: string } | null>(null);

  const [isPathViewPending, setPathViewPending] =
    useState(false);

  // "Watch FIFO", a live-polling FifoWatchModal (see
  // handleProcessMenuSelect's "watch-fifo" branch) rather than a
  // one-shot processCommandOutput.
  const [fifoWatch, setFifoWatch] = useState<{
    title: string;
    processName: string;
    optionLabel: string;
    taskIndex?: number;
  } | null>(null);

  // "Show node state" on a node of a resident program.
  const [nodeState, setNodeState] =
    useState<{ process: ProgramProcess; taskIndex?: number } | null>(null);

  // "Show batch runs" on a launcher node, which is never a task of an array.
  const [batchRunsOf, setBatchRunsOf] =
    useState<ProgramProcess | null>(null);

  // Set instead of opening fifoWatch directly whenever a process has
  // more than one mirrored output fifo option, mirrors
  // processTaskPicker's own "pick first" pattern.
  const [fifoPicker, setFifoPicker] = useState<{
    process: ProgramProcess;
    options: ProgramOption[];
    taskIndex?: number;
  } | null>(null);

  // Takes a right click on a canvas node; opens the menu of its process (see
  // ProcessContextMenu), the process read from the store, as the canvas node
  // draws it
  const onNodeContextMenu = useCallback(
    (event: React.MouseEvent, node: Node<ProgramProcessData>) => {
      event.preventDefault();
      setProcessContextMenu({
        process: program.processes.find(process => process.id === node.id) ?? node.data.process,
        x: event.clientX,
        y: event.clientY,
      });
    },
    [program]
  );

  async function fetchProcessOutput(
    process: ProgramProcess,
    kind: ProcessOutputKind,
    taskIndex?: number
  ): Promise<{ title: string; output: string }> {

    const taskSuffix = taskIndex !== undefined ? ` [task ${taskIndex}]` : "";
    const title = `${process.name}${taskSuffix}: ${OUTPUT_KIND_LABEL[kind]}`;

    let output: string;
    if (kind === "stdout") {
      output = await getProcessStdout(program, process.name, taskIndex);
    } else if (kind === "sched-out") {
      output = await getProcessSchedOut(program, process.name, taskIndex);
    } else {
      output = await getProcessOpts(program, process.name, taskIndex);
    }

    return { title, output };

  }

  // "Show inputs and outputs". Takes a process and the index of the task,
  // undefined for a process that ran as one task; returns what the dialog
  // shows: the options of the task with the value that it was given for each,
  // the fanout families too large to list, and the delivery channel of each
  // option. Throws what the request throws.
  async function fetchProcessIO(
    process: ProgramProcess,
    taskIndex?: number
  ): Promise<{
    processName: string;
    options: ProgramOption[];
    resolvedValues: Record<string, string>;
    families: FanoutFamily[];
    deliveryChannels: Map<string, OptionChannel>;
  }> {

    const resolvedValues = await getProcessResolvedOptions(program, process.name, taskIndex);

    // A specification (cpus, mem, ...) is shown in the "Specifications" of
    // the inspector, and a task shaping option is no option of any task.
    // Not commandLine: an output such as "-outf" is no command line option
    const candidates = process.options.filter(o => !o.fromProcessSpec && !o.taskShaping);

    // The channel through which the data of each option gets to the
    // process, found from candidates (real option ids, matching
    // program.edges) before fanout expansion synthesizes any "id:index"
    // ones: a connected input reads a FIFO or a value descriptor through
    // channel "none".
    const deliveryChannels = new Map(
      candidates.map(option => [option.id, getDeliveryChannel(program, process.id, option)])
    );

    // isFanoutOption/countSourceOptionId are only meaningful on a
    // "standard"-mode process (see models/option.ts), elsewhere a
    // label ending in "-ith" is just an ordinary option.
    const { options, families } = process.optionsHandler.mode === "standard"
      ? expandFanoutOptions(candidates, resolvedValues)
      : { options: candidates, families: [] };

    return {
      processName: process.name,
      options,
      resolvedValues,
      families,
      deliveryChannels,
    };

  }

  // "Watch FIFO". Takes a process and the index of the task, undefined for a
  // process that ran as one task; opens the dialog on its mirrored output
  // FIFO, asks which one when it has several, or says that it has none.
  // Returns nothing.
  function openFifoWatch(process: ProgramProcess, taskIndex?: number) {

    const mirroredOptions = process.options.filter(
      o => o.channel === "fifo" && o.direction === "output" && o.mirror
    );

    if (mirroredOptions.length === 0) {
      setProcessCommandOutput({
        title: process.name,
        output: 'No mirrored output fifo on this process. Enable "Mirror" on an output fifo option first.',
      });
    } else if (mirroredOptions.length === 1) {
      setFifoWatch({
        title: `${process.name}: ${mirroredOptions[0].label} (fifo)`,
        processName: process.name,
        optionLabel: mirroredOptions[0].label,
        taskIndex,
      });
    } else {
      setFifoPicker({ process, options: mirroredOptions, taskIndex });
    }

  }

  function handleFifoPickerSelect(option: ProgramOption) {

    if (!fifoPicker) {
      return;
    }

    setFifoWatch({
      title: `${fifoPicker.process.name}: ${option.label} (fifo)`,
      processName: fifoPicker.process.name,
      optionLabel: option.label,
      taskIndex: fifoPicker.taskIndex,
    });

    setFifoPicker(null);

  }

  // Takes the action chosen in the context menu of a process; runs it on the
  // process, or on one of its tasks, asking which one when the process ran as
  // several; shows the outcome in a dialog and closes the menu. Returns nothing.
  async function handleProcessMenuSelect(action: ProcessMenuAction) {

    if (!processContextMenu) {
      return;
    }

    // As the run knows it: the user may have renamed or edited it since
    const process =
      programOfRun.processes.find(candidate => candidate.id === processContextMenu.process.id) ??
      processContextMenu.process;

    setProcessOutputPending(true);

    try {

      // An action on the process itself reads no task
      if (isProcessAction(action)) {
        await runProcessAction(process, action);
        return;
      }

      // No index (a process that ran as one task) or a single one: that task,
      // with no picker; more than one: the user chooses
      const taskIndices = await getProcessTasks(program, process.name);

      if (taskIndices.length > 1) {
        setProcessTaskPicker({ process, action, taskIndices });
        return;
      }

      await showTaskAction(process, action, taskIndices[0]);

    } catch (err) {
      setProcessCommandOutput({
        title: process.name,
        output: err instanceof Error ? err.message : "Failed to inspect process execution.",
      });
    } finally {
      setProcessContextMenu(null);
      setProcessOutputPending(false);
    }

  }

  // Takes a process and an action on the process itself; runs it and shows
  // the outcome. Returns nothing; throws what the request throws.
  async function runProcessAction(process: ProgramProcess, action: ProcessAction) {

    // debasher_stop -p stops every task of the process at once
    if (action === "stop") {
      const result = await stopProcess(program, process.name);
      setProcessCommandOutput({
        title: `${process.name}: stop`,
        message: result.exitCode === 0
          ? "The process was stopped."
          : `debasher_stop ended with exit code ${result.exitCode}. What it printed:`,
        output: result.output,
      });
    } else if (action === "restart") {
      await askRestartNode(process);
    } else if (action === "relaunch") {
      const result = await relaunchNode(programOfRun, process.name);
      setProcessCommandOutput({
        title: `${process.name}: relaunch`,
        message: describeRelaunchOutcome(result.relaunched, result.exitCode, isDurable(programOfRun)),
        output: result.output,
      });
    } else {
      setBatchRunsOf(process);
    }

  }

  // Takes a process, an action on a task and the index of the task, undefined
  // for a process that ran as one task; shows what the action reads of that
  // task. Returns nothing; throws what the request throws.
  async function showTaskAction(process: ProgramProcess, action: TaskAction, taskIndex?: number) {
    if (action === "io") {
      setProcessIO(await fetchProcessIO(process, taskIndex));
    } else if (action === "node-state") {
      setNodeState({ process, taskIndex });
    } else if (action === "watch-fifo") {
      openFifoWatch(process, taskIndex);
    } else {
      setProcessCommandOutput(await fetchProcessOutput(process, action, taskIndex));
    }
  }

  // "Restart node" asks first, with a warning that says what the restart
  // does. When the node has a channel whose two ends restart together, the
  // warning says that it may lose what it held: without a Supervisor always,
  // with one only when it was launched with -no-hold-fifos.
  async function askRestartNode(process: ProgramProcess) {

    const supervised = hasSupervisor(programOfRun.processes);

    const losesHeldChannel =
      restartsWithBothEnds(programOfRun.edges, process.id) &&
      (!supervised || await wasLaunchedWithNoHoldFifos(programOfRun));

    setRestartConfirm({
      process,
      warning: buildRestartNodeWarning(process, supervised, losesHeldChannel, isDurable(programOfRun)),
    });

  }

  async function handleConfirmRestart() {

    if (!restartConfirm) {
      return;
    }

    const { process } = restartConfirm;
    setRestartConfirm(null);

    try {
      const result = await restartNode(programOfRun, process.name);
      setProcessCommandOutput({
        title: `${process.name}: restart`,
        message: describeRestartOutcome(hasSupervisor(programOfRun.processes), result, isDurable(programOfRun)),
        output: result.output,
      });
    } catch (err) {
      setProcessCommandOutput({
        title: `${process.name}: restart`,
        output: err instanceof Error ? err.message : "Failed to restart the node.",
      });
    }

  }

  // "Add test": asks which file to write (see AddTestDialog), which then
  // opens in the program files panel. The file goes into the home
  // directory, so the program has to have been saved.
  function handleAddTest(process: ProgramProcess) {

    setProcessContextMenu(null);

    if (!program.homeDir.trim()) {
      setProcessCommandOutput({ title: `${process.name}: add test`, output: "Save the program before adding a test." });
      return;
    }

    setAddTestOf(process);

  }

  // The inspection actions of a node of a resident program, enabled once the
  // node has been launched, whatever the run phase.
  function listResidentInspections(process: ProgramProcess): ResidentInspection[] {

    if (!isResident) {
      return [];
    }

    const disabled = !wasLaunched(processStatuses[process.name]);
    const inspections: ResidentInspection[] = [];

    if (offersShowNodeState(process)) {
      inspections.push({ label: "Show node state", action: "node-state", disabled });
    }

    if (offersShowBatchRuns(process)) {
      inspections.push({ label: "Show batch runs", action: "batch-runs", disabled });
    }

    return inspections;

  }

  async function handleTaskPickerConfirm(taskIndex: number) {

    if (!processTaskPicker) {
      return;
    }

    const { process, action } = processTaskPicker;

    setTaskPickerPending(true);
    setTaskPickerError(null);

    try {
      await showTaskAction(process, action, taskIndex);
      setProcessTaskPicker(null);
    } catch (err) {
      setTaskPickerError(err instanceof Error ? err.message : "Failed to get process output.");
    } finally {
      setTaskPickerPending(false);
    }

  }

  function handleTaskPickerCancel() {
    setProcessTaskPicker(null);
    setTaskPickerError(null);
  }

  async function handleViewPath(option: ProgramOption, resolvedValue: string) {

    setPathViewPending(true);

    try {
      const result = await inspectPath(resolvedValue);
      const title = `${option.label}: ${resolvedValue}`;

      setPathContent({ title, output: formatPathInspection(resolvedValue, result) });
    } catch (err) {
      setPathContent({
        title: option.label,
        output: err instanceof Error ? err.message : "Failed to inspect path.",
      });
    } finally {
      setPathViewPending(false);
    }

  }

  return (
    <div
      style={{
        width: "100%",
        height: "100%",
      }}
    >
      <LabelEdgeFocusContext.Provider value={labelEdgeFocus}>
        <ReactFlow
          nodes={localNodes}
          edges={localEdges}
          nodeTypes={nodeTypes}
          edgeTypes={edgeTypes}
          onConnect={onConnect}
          isValidConnection={isValidConnection}
          onNodeClick={onNodeClick}
          onNodeContextMenu={onNodeContextMenu}
          onEdgeContextMenu={onEdgeContextMenu}
          onPaneClick={onPaneClick}
          onNodesChange={onNodesChange}
          onEdgesChange={onEdgesChange}
          onBeforeDelete={onBeforeDelete}
          deleteKeyCode={["Delete", "Backspace"]}
          fitView
        >
          <Background />
          <Controls />
          <MiniMap />

          <Panel position="top-left" style={FILES_PANEL_STYLE}>
            <ProgramFilesPanel openRequest={filesPanelRequest} />
          </Panel>

          <Panel position="top-right" style={LEGEND_PANEL_STYLE}>
            <CanvasLegend programType={program.programType} />
          </Panel>

          <Panel position="bottom-left" style={CLAUDE_MINI_PANEL_STYLE}>
            <ClaudeTerminalMini />
          </Panel>

          {!isResident && runPhase !== "idle" && showsGeneralIndicator(runPhase, runEndSeen) &&
            !indicatorDismissed && (
            <Panel position="bottom-right" style={RUN_INDICATOR_PANEL_STYLE}>
              <RunStatusIndicator
                phase={runPhase}
                output={runOutput}
                stopped={runStoppedByTab}
                // The run log holds the output of the run only when this tab
                // launched it with the built-in scheduler; under Slurm it holds
                // what the submission printed
                runLogPath={runLaunchedByTab && program.executionOptions.scheduler === "BUILTIN"
                  ? `${program.outputDir.replace(/\/+$/, "")}/${RUN_LOG_NAME}`
                  : undefined}
                onHide={dismissIndicator}
              />
            </Panel>
          )}

          {isResident && residentPhase !== "new" &&
            !indicatorDismissed && (
            <Panel position="bottom-right" style={RUN_INDICATOR_PANEL_STYLE}>
              <ResidentRunIndicator
                phase={residentPhase}
                inOrder={inOrder}
                durable={program.durability !== "non-durable"}
                onHide={dismissIndicator}
              />
            </Panel>
          )}
        </ReactFlow>
      </LabelEdgeFocusContext.Provider>

      {edgeContextMenu && (
        <EdgeContextMenu
          x={edgeContextMenu.x}
          y={edgeContextMenu.y}
          actions={edgeContextMenu.actions}
          onSelect={action => {
            setEdgeDisplay(action.edgeIds, action.display);
            setEdgeContextMenu(null);
          }}
          onClose={() => setEdgeContextMenu(null)}
        />
      )}

      {processContextMenu && (
        <ProcessContextMenu
          x={processContextMenu.x}
          y={processContextMenu.y}
          isPending={isProcessOutputPending}
          isResident={isResident}
          residentInspections={listResidentInspections(processContextMenu.process)}
          onSelect={handleProcessMenuSelect}
          onClose={() => setProcessContextMenu(null)}
          nodeActions={getNodeActions(programOfRun, processContextMenu.process, residentPhase, isRunInProgress)}
          onAddTest={
            offersAddTest(program, processContextMenu.process)
              ? () => handleAddTest(processContextMenu.process)
              : undefined
          }
          canvasAction={
            program.programType === "resident" &&
            processContextMenu.process.nodeKind === "Supervisor"
              ? {
                  label: showWiring ? "Hide Supervisor wiring" : "Show Supervisor wiring",
                  onSelect: () => {
                    setShowWiring(shown => !shown);
                    setProcessContextMenu(null);
                  },
                }
              : undefined
          }
        />
      )}

      {addTestOf && (
        <AddTestDialog
          program={program}
          process={addTestOf}
          onOpen={(path, notice) => {
            setFilesPanelRequest({ path, notice, nonce: Date.now() });
            setAddTestOf(null);
          }}
          onClose={() => setAddTestOf(null)}
        />
      )}

      {processTaskPicker && (
        <ProcessTaskPicker
          processName={processTaskPicker.process.name}
          kindLabel={MENU_ACTION_LABEL[processTaskPicker.action]}
          taskIndices={processTaskPicker.taskIndices}
          isPending={isTaskPickerPending}
          error={taskPickerError}
          onConfirm={handleTaskPickerConfirm}
          onCancel={handleTaskPickerCancel}
        />
      )}

      {restartConfirm && (
        <ConfirmDialog
          title={`Restart node ${restartConfirm.process.name}?`}
          confirmLabel="Restart"
          onConfirm={handleConfirmRestart}
          onCancel={() => setRestartConfirm(null)}
        >
          {restartConfirm.warning.map(paragraph => (
            <p key={paragraph} style={{ margin: 0 }}>
              {paragraph}
            </p>
          ))}
        </ConfirmDialog>
      )}

      {processCommandOutput && (
        <CommandOutputModal
          title={processCommandOutput.title}
          message={processCommandOutput.message}
          output={processCommandOutput.output}
          onClose={() => setProcessCommandOutput(null)}
        />
      )}

      {processIO && (
        <ProcessIOModal
          processName={processIO.processName}
          options={processIO.options}
          resolvedValues={processIO.resolvedValues}
          families={processIO.families}
          deliveryChannels={processIO.deliveryChannels}
          isViewPending={isPathViewPending}
          onViewPath={handleViewPath}
          onClose={() => setProcessIO(null)}
        />
      )}

      {pathContent && (
        <CommandOutputModal
          title={pathContent.title}
          output={pathContent.output}
          onClose={() => setPathContent(null)}
        />
      )}

      {fifoPicker && (
        <Dialog title={`${fifoPicker.process.name}: pick a mirrored fifo`} style={{ width: 320 }}>

          {fifoPicker.options.map(option => (
            <button key={option.id} onClick={() => handleFifoPickerSelect(option)}>
              {option.label}
            </button>
          ))}
          <DialogButtons>
            <button onClick={() => setFifoPicker(null)}>
              Cancel
            </button>
          </DialogButtons>

        </Dialog>
      )}

      {nodeState && (
        <NodeStateModal
          process={nodeState.process}
          taskIndex={nodeState.taskIndex}
          onClose={() => setNodeState(null)}
        />
      )}

      {batchRunsOf && (
        <BatchRunsModal
          process={batchRunsOf}
          onClose={() => setBatchRunsOf(null)}
        />
      )}

      {fifoWatch && (
        <FifoWatchModal
          title={fifoWatch.title}
          program={program}
          processName={fifoWatch.processName}
          optionLabel={fifoWatch.optionLabel}
          taskIndex={fifoWatch.taskIndex}
          onClose={() => setFifoWatch(null)}
        />
      )}
    </div>
  );
}

// Takes the run phase of a resident program and whether a stopped program
// stopped in order; returns what its indicator shows, which tells a stop in
// order from an abrupt one.
function describeResidentIndicator(phase: string, inOrder: boolean): string {
  return phase === "stopped" ? `stopped:${inOrder}` : phase;
}

// Takes whether the program has a Supervisor, what /restart-node answered
// and whether the program is durable; returns the message of the restart:
// the relaunch by hand without a Supervisor, or what the stop of the node
// left to the Supervisor.
function describeRestartOutcome(
  supervised: boolean,
  result: RelaunchResult,
  durable: boolean,
): string {
  if (!supervised) {
    return describeRelaunchOutcome(result.relaunched, result.exitCode, durable);
  }
  if (result.exitCode !== 0) {
    return `debasher_stop ended with exit code ${result.exitCode}. What it printed:`;
  }
  return "The node was stopped, and the Supervisor relaunches it " +
    (durable ? "from its last checkpoint and its input log." : "with its initial state.");
}
