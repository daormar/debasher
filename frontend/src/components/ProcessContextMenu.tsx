import ContextMenu, { type ContextMenuItem } from "./ContextMenu";

const MENU_ITEMS = [
  "Show options",
  "Show stdout",
  "Show scheduler output",
  "Show inputs and outputs",
  "Watch FIFO",
] as const;

export type ProcessOutputKind = "stdout" | "sched-out" | "opts";

// "io" opens the structured "Show inputs and outputs" modal rather
// than a plain-text CommandOutputModal, see ProgramCanvas's onSelect.
// "watch-fifo" opens FifoWatchModal on one of this process's mirrored
// output fifo options (see ProgramCanvas's handleProcessMenuSelect).
// "stop" calls stopProcess directly, skipping the task-index flow the
// other actions go through, debasher_stop -p has no per-task variant.
// "restart" is "Restart node" on a node of a resident program, which asks
// for confirmation first; "relaunch" is "Relaunch node" in a resident
// program without a Supervisor.
// "node-state" opens NodeStateModal and "batch-runs" BatchRunsModal, on a
// node of a resident program.
export type ProcessMenuAction = ProcessAction | TaskAction;

// The actions on the process itself, which read no task.
export type ProcessAction = "stop" | "restart" | "relaunch" | "batch-runs";

// The actions that read one task of the process, which is asked for when the
// process ran as several.
export type TaskAction = ProcessOutputKind | "io" | "watch-fifo" | "node-state";

const PROCESS_ACTIONS: readonly ProcessMenuAction[] = ["stop", "restart", "relaunch", "batch-runs"];

// Takes an action of the menu; returns whether it acts on the process itself
// and reads no task.
export function isProcessAction(action: ProcessMenuAction): action is ProcessAction {
  return PROCESS_ACTIONS.includes(action);
}

// An inspection action of a node of a resident program, listed after the
// others: "Show node state" and, on a launcher node, "Show batch runs".
export interface ResidentInspection {
  label: "Show node state" | "Show batch runs";
  action: "node-state" | "batch-runs";
  disabled: boolean;
}

// An action on the process itself (see models/nodeActions.ts)
export type { NodeAction } from "../models/nodeActions";
import type { NodeAction } from "../models/nodeActions";

const KIND_BY_ITEM: Record<(typeof MENU_ITEMS)[number], ProcessMenuAction> = {
  "Show options": "opts",
  "Show stdout": "stdout",
  "Show scheduler output": "sched-out",
  "Show inputs and outputs": "io",
  "Watch FIFO": "watch-fifo",
};

interface Props {
  x: number;
  y: number;
  isPending: boolean;
  // In a resident program "Watch FIFO" is not offered, since the engine
  // refuses --mirror there, and `residentInspections` are.
  isResident: boolean;
  residentInspections: ResidentInspection[];
  onSelect: (action: ProcessMenuAction) => void;
  onClose: () => void;
  nodeActions: NodeAction[];
  // "Add test", which writes a test skeleton for the process, on a process
  // that offers it (see offersAddTest).
  onAddTest?: () => void;
  // An action of the canvas rather than of the execution of the process,
  // listed after the others: on the Supervisor, showing or hiding the
  // Supervisor wiring.
  canvasAction?: { label: string; onSelect: () => void };
}

export default function ProcessContextMenu({
  x,
  y,
  isPending,
  isResident,
  residentInspections,
  onSelect,
  onClose,
  nodeActions,
  onAddTest,
  canvasAction,
}: Props) {

  const offered = MENU_ITEMS.filter(item => !(isResident && item === "Watch FIFO"));

  const items: ContextMenuItem[] = [
    ...offered.map(item => ({
      label: item,
      onSelect: () => onSelect(KIND_BY_ITEM[item]),
      disabled: isPending,
    })),
    ...[...residentInspections, ...nodeActions].map(item => ({
      ...item,
      onSelect: () => onSelect(item.action),
      disabled: isPending || item.disabled,
    })),
  ];

  if (onAddTest) {
    items.push({ label: "Add test", onSelect: onAddTest, disabled: isPending, separated: true });
  }

  if (canvasAction) {
    items.push({ ...canvasAction, separated: true });
  }

  return <ContextMenu x={x} y={y} items={items} onClose={onClose} />;

}
