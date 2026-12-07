import { useMemo, useState } from "react";

import { listProgramCommandLineOptions } from "../models/node";
import type { ProgramOption } from "../models/option";
import { useProgram } from "../store/ProgramContext";
import Dialog, { DialogButtons } from "./Dialog";

interface Props {
  onClose: () => void;
}

export default function ProgramOptionsEditor({ onClose }: Props) {

  const {
    program,
    setProgramOptions,
  } = useProgram();

  const options = useMemo(
    () => listProgramCommandLineOptions(program),
    [program.programType, program.processes]
  );

  const mandatoryOptions = useMemo(
    () => options.filter(option => option.mandatory),
    [options]
  );

  const optionalOptions = useMemo(
    () => options.filter(option => !option.mandatory),
    [options]
  );

  const [draft, setDraft] =
    useState<Record<string, string>>(() => {

      const initial: Record<string, string> = {};

      for (const option of options) {
        initial[option.label] =
          program.programOptions[option.label] ?? option.value;
      }

      return initial;

    });

  function handleSave() {
    setProgramOptions(draft);
    onClose();
  }

  function renderOption(option: ProgramOption) {

    return (

      <div key={option.label}>

        <label style={{ fontSize: 14 }}>
          {option.label}
        </label>

        {option.dataType === "None" ? (

          <input

            type="checkbox"

            checked={Boolean(draft[option.label])}

            onChange={(event) =>
              setDraft(current => ({
                ...current,
                [option.label]: event.target.checked ? "true" : "",
              }))
            }

          />

        ) : (

          <input

            type={option.dataType === "int" || option.dataType === "float" ? "number" : "text"}

            step={option.dataType === "float" ? "any" : undefined}

            value={draft[option.label] ?? ""}

            onChange={(event) =>
              setDraft(current => ({
                ...current,
                [option.label]: event.target.value,
              }))
            }

            style={{
              width: "100%",
            }}

          />

        )}

        {option.description && (
          <div style={{ fontSize: 12, color: "#888" }}>
            {option.description}
          </div>
        )}

      </div>

    );

  }

  return (

    <Dialog title="Program options" style={{ width: "60%", maxWidth: 480 }}>

      {options.length === 0 ? (

        <p style={{ fontSize: 14, color: "#666" }}>
          No command line options declared. Mark an option as
          "Command line" on a process to have it appear here.
        </p>

      ) : (

        <>

          {mandatoryOptions.length > 0 && (

            <>

              <h4 style={{ margin: "8px 0 0" }}>
                Mandatory
              </h4>

              {mandatoryOptions.map(renderOption)}

            </>

          )}

          {optionalOptions.length > 0 && (

            <>

              <h4 style={{ margin: "8px 0 0" }}>
                Optional
              </h4>

              {optionalOptions.map(renderOption)}

            </>

          )}

        </>

      )}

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
