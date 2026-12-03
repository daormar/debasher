import Dialog, { DialogButtons } from "./Dialog";

interface Props {
  outputDir: string;
  isPending: boolean;
  error: string | null;
  onConfirm: () => void;
  onCancel: () => void;
}

export default function ResetOutputDirConfirm({
  outputDir,
  isPending,
  error,
  onConfirm,
  onCancel,
}: Props) {

  return (

    <Dialog title={<span style={{ color: "#b00020" }}>Reset output directory?</span>} style={{ width: "60%", maxWidth: 480 }}>

      <p style={{ margin: 0, fontSize: 14 }}>
        This will permanently delete everything inside:
      </p>

      <code
        style={{
          fontSize: 13,
          wordBreak: "break-all",
          background: "#f5f5f5",
          padding: "4px 6px",
          borderRadius: 4,
        }}
      >
        {outputDir}
      </code>

      <p style={{ margin: 0, fontSize: 14 }}>
        This cannot be undone.
      </p>

      {error && (
        <div style={{ color: "#b00020", fontSize: 13 }}>
          {error}
        </div>
      )}

      <DialogButtons>

        <button onClick={onCancel} disabled={isPending}>
          Cancel
        </button>

        <button
          onClick={onConfirm}
          disabled={isPending}
          style={{
            background: "#b00020",
            color: "#fff",
            border: "none",
            borderRadius: 4,
            padding: "6px 12px",
            cursor: isPending ? "default" : "pointer",
          }}
        >
          {isPending ? "Resetting..." : "Reset"}
        </button>

      </DialogButtons>

    </Dialog>

  );

}
