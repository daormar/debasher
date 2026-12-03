import ConfirmDialog from "./ConfirmDialog";
import { DialogError } from "./Dialog";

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

    <ConfirmDialog
      title="Reset output directory?"
      confirmLabel={isPending ? "Resetting..." : "Reset"}
      isPending={isPending}
      onConfirm={onConfirm}
      onCancel={onCancel}
    >

      <p style={{ margin: 0 }}>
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

      <p style={{ margin: 0 }}>
        This cannot be undone.
      </p>

      <DialogError message={error} />

    </ConfirmDialog>

  );

}
