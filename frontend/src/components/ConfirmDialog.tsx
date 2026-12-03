import type { ReactNode } from "react";
import Dialog, { DialogButtons } from "./Dialog";

interface Props {
  title: string;
  children: ReactNode;
  confirmLabel: string;
  onConfirm: () => void;
  onCancel: () => void;
}

// Asks the user to confirm a destructive action, with a warning that says
// what it does.
export default function ConfirmDialog({
  title,
  children,
  confirmLabel,
  onConfirm,
  onCancel,
}: Props) {

  return (

    <Dialog title={<span style={{ color: "#b00020" }}>{title}</span>} style={{ width: "60%", maxWidth: 480, fontSize: 14 }}>

      {children}

      <DialogButtons>

        <button onClick={onCancel}>
          Cancel
        </button>

        <button
          onClick={onConfirm}
          style={{
            background: "#b00020",
            color: "#fff",
            border: "none",
            borderRadius: 4,
            padding: "6px 12px",
            cursor: "pointer",
          }}
        >
          {confirmLabel}
        </button>

      </DialogButtons>

    </Dialog>

  );

}
