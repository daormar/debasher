import Dialog, { DialogButtons } from "./Dialog";

interface Props {
  title: string;
  // What the outcome means, shown as text above what the tool printed.
  message?: string;
  output: string;
  onClose: () => void;
}

export default function CommandOutputModal({ title, message, output, onClose }: Props) {

  return (

    // A fixed width, whatever the output, which scrolls inside it: a long path
    // in the output never widens the dialog
    <Dialog title={title} style={{ width: "min(900px, 90vw)", maxHeight: "80vh", boxSizing: "border-box" }}>

      {message && (
        <p style={{ margin: 0, fontSize: 14, overflowWrap: "anywhere" }}>
          {message}
        </p>
      )}

      <pre
        style={{
          width: "100%",
          minHeight: 0,
          maxHeight: "60vh",
          margin: 0,
          padding: 8,
          background: "#f5f5f5",
          border: "1px solid #ddd",
          borderRadius: 4,
          fontFamily: "ui-monospace, Consolas, monospace",
          fontSize: 13,
          whiteSpace: "pre",
          overflow: "auto",
          boxSizing: "border-box",
        }}
      >
        {output || "No output."}
      </pre>

      <DialogButtons>

        <button onClick={onClose}>
          Close
        </button>

      </DialogButtons>

    </Dialog>

  );

}
