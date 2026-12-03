import { useRef } from "react";

import { useClickOutside } from "./useClickOutside";

export interface ContextMenuItem {
  label: string;
  onSelect: () => void;
  disabled?: boolean;
  // Drawn in the color of what cannot be undone.
  destructive?: boolean;
  // Whether a line sets it apart from the items above it.
  separated?: boolean;
}

interface Props {
  x: number;
  y: number;
  items: ContextMenuItem[];
  onClose: () => void;
}

// A right-click menu of the canvas, opened at a point of the window, which a
// click outside it closes.
export default function ContextMenu({ x, y, items, onClose }: Props) {

  const containerRef = useRef<HTMLDivElement>(null);

  useClickOutside(containerRef, true, onClose);

  return (

    <div
      ref={containerRef}
      style={{
        position: "fixed",
        top: y,
        left: x,
        background: "#fff",
        border: "1px solid #ccc",
        borderRadius: 4,
        boxShadow: "0 2px 8px rgba(0, 0, 0, 0.15)",
        display: "flex",
        flexDirection: "column",
        minWidth: 200,
        zIndex: 1000,
      }}
    >

      {items.map(item => (
        <button
          key={item.label}
          onClick={item.onSelect}
          disabled={item.disabled}
          style={{
            textAlign: "left",
            padding: "8px 12px",
            border: "none",
            borderTop: item.separated ? "1px solid #eee" : "none",
            background: "none",
            cursor: "pointer",
            color: item.destructive ? "#c0392b" : undefined,
          }}
        >
          {item.label}
        </button>
      ))}

    </div>

  );

}
