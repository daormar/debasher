import { useState } from "react";

import { useProgram } from "../store/ProgramContext";
import Dialog, { DialogButtons } from "./Dialog";

interface Props {
  onClose: () => void;
}

export default function ProgramDescriptionEditor({ onClose }: Props) {

  const {
    program,
    setDescription,
  } = useProgram();

  const [draft, setDraft] =
    useState(program.description);

  function handleSave() {
    setDescription(draft);
    onClose();
  }

  return (

    <Dialog title="Description" style={{ width: "60%", maxWidth: 720 }}>

      <textarea

        value={draft}

        onChange={(event) =>
          setDraft(event.target.value)
        }

        rows={16}

        placeholder="Describe what this program does..."

        style={{
          width: "100%",
          resize: "vertical",
        }}

      />

      <DialogButtons>

        <button onClick={onClose}>
          Cancel
        </button>

        <button onClick={handleSave}>
          Save
        </button>

      </DialogButtons>

    </Dialog>

  );

}
