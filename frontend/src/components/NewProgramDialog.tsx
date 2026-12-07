import { useState } from "react";

import { DURABILITY_MODES, type Durability, type ProgramType } from "../models/program";
import Dialog, { DialogButtons, DialogError } from "./Dialog";
import RadioChoices from "./RadioChoices";

interface Props {
  onCreate: (name: string, programType: ProgramType, durability: Durability) => void;
  onClose: () => void;
}

// The type of a program is chosen here, once: it never changes
// afterwards, since the two types accept different processes and
// connections.
const PROGRAM_TYPES: { value: ProgramType; label: string; description: string }[] = [
  {
    value: "general",
    label: "General program",
    description: "A run that starts and finishes.",
  },
  {
    value: "resident",
    label: "Resident program",
    description:
      "Nodes that stay alive, keep state, recover from crashes and go " +
      "through rounds. The type cannot be changed later.",
  },
];

// Takes what to do with the new program and what to do on close; shows the
// dialog that names a new program and chooses its type and, for a resident
// program, its durability mode, and calls onCreate with them.
export default function NewProgramDialog({ onCreate, onClose }: Props) {

  const [name, setName] =
    useState("");

  const [programType, setProgramType] =
    useState<ProgramType>("general");

  const [durability, setDurability] =
    useState<Durability>("durable");

  const [error, setError] =
    useState<string | null>(null);

  function handleCreate() {

    if (!name.trim()) {
      setError("Please enter a program name.");
      return;
    }

    onCreate(name.trim(), programType, programType === "resident" ? durability : "durable");

  }

  return (

    <Dialog title="New program" style={{ width: "60%", maxWidth: 480 }}>

      <label style={{ fontSize: 14 }}>
        Program name
      </label>

      <input

        type="text"

        value={name}

        onChange={(event) =>
          setName(event.target.value)
        }

        onKeyDown={(event) => {
          if (event.key === "Enter") {
            handleCreate();
          }
        }}

        placeholder="My program"

        autoFocus

        style={{
          width: "100%",
        }}

      />

      <label style={{ fontSize: 14 }}>
        Program type
      </label>

      <RadioChoices name="program-type" choices={PROGRAM_TYPES} value={programType} onChange={setProgramType} />

      {programType === "resident" && (
        <>
          <label style={{ fontSize: 14 }}>
            Durability mode
          </label>

          <RadioChoices name="durability" choices={DURABILITY_MODES} value={durability} onChange={setDurability} />
        </>
      )}

      <DialogError message={error} />

      <DialogButtons>

        <button onClick={onClose}>
          Cancel
        </button>

        <button onClick={handleCreate}>
          Create
        </button>

      </DialogButtons>

    </Dialog>

  );

}
