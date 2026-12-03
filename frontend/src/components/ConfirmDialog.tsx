import type { ReactNode } from "react";
import Dialog, { DialogButtons } from "./Dialog";

interface Props {
  title: string;
  children: ReactNode;
  confirmLabel: string;
  // Whether what was confirmed is being done, which takes no other click.
  isPending?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

// Asks the user to confirm a destructive action, with a warning that says
// what it does.
export default function ConfirmDialog({
  title,
  children,
  confirmLabel,
  isPending = false,
  onConfirm,
  onCancel,
}: Props) {

  return (

    <Dialog
      title={<span style={{ color: "#b00020" }}>{title}</span>}
      style={{ width: "60%", maxWidth: 480, fontSize: 14 }}
    >

      {children}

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
          {confirmLabel}
        </button>

      </DialogButtons>

    </Dialog>

  );

}
