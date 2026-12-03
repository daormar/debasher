import type { EdgeDisplayAction } from "../models/edgeDisplay";
import ContextMenu from "./ContextMenu";

interface Props {
  x: number;
  y: number;
  actions: EdgeDisplayAction[];
  onSelect: (action: EdgeDisplayAction) => void;
  onClose: () => void;
}

/**
 * The right-click menu of an edge of the canvas: how the edge, or every
 * edge of its output, is drawn (see edgeDisplayActions).
 */
export default function EdgeContextMenu({ x, y, actions, onSelect, onClose }: Props) {
  const items = actions.map(action => ({ label: action.label, onSelect: () => onSelect(action) }));
  return <ContextMenu x={x} y={y} items={items} onClose={onClose} />;
}
