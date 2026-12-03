import { useId, type CSSProperties, type ReactNode } from "react";

interface Props {
  title: ReactNode;
  // What goes at the right of the title, if anything.
  titleControls?: ReactNode;
  // The size of the box, and whatever else of its style is its own.
  style: CSSProperties;
  children: ReactNode;
}

// The frame of a dialog: the page behind it in grey, and a white box with the
// title and, below, the children in a column.
export default function Dialog({ title, titleControls, style, children }: Props) {

  const titleId = useId();

  return (

    <div
      style={{
        position: "fixed",
        inset: 0,
        background: "rgba(0, 0, 0, 0.4)",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        // Above the canvas and the panels. A dialog opened from another one
        // comes later in the page, and so above it
        zIndex: 1000,
      }}
    >

      <div
        role="dialog"
        aria-labelledby={titleId}
        style={{
          background: "#fff",
          borderRadius: 4,
          padding: 16,
          display: "flex",
          flexDirection: "column",
          gap: 8,
          ...style,
        }}
      >

        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
          {/* A long name in the title, with no spaces to wrap at, never
              widens the box */}
          <h3 id={titleId} style={{ margin: 0, overflowWrap: "anywhere" }}>
            {title}
          </h3>
          {titleControls}
        </div>

        {children}

      </div>

    </div>

  );

}

// The row of buttons at the end of a dialog, which are its children.
export function DialogButtons({ children }: { children: ReactNode }) {
  return (
    <div style={{ display: "flex", justifyContent: "flex-end", flexWrap: "wrap", gap: 8 }}>
      {children}
    </div>
  );
}
