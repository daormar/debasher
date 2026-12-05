import type { CSSProperties } from "react";

// The panel of a menu that opens over the editor (the Run and Help menus of
// the toolbar, the context menus of the canvas): each menu adds where it
// opens and how wide it is at least.
export const MENU_PANEL_STYLE: CSSProperties = {
  background: "#fff",
  border: "1px solid #ccc",
  borderRadius: 4,
  boxShadow: "0 2px 8px rgba(0, 0, 0, 0.15)",
  display: "flex",
  flexDirection: "column",
  zIndex: 1000,
};
