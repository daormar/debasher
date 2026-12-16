import { useState } from "react";

import { useProgram } from "../store/ProgramContext";
import type { ComputationalSpecs, ProgramProcess } from "../models/process";
import { DEFAULT_COMPUTATIONAL_SPECS, findSpecNumberRule } from "../models/process";
import { RESIDENT_SPEC_FIELDS, RESIDENT_SPEC_LABELS, YES_OR_NO_SPEC_FIELDS } from "../models/node";
import Dialog, { DialogButtons, DialogError } from "./Dialog";

// The schedulers that a ProgramLauncher may give its batch runs.
const BATCH_SCHEDULERS = ["BUILTIN", "SLURM"];

interface Props {
  process: ProgramProcess;
  onClose: () => void;
}

// Takes the value of a specification; returns its text in the editor: a yes or
// no one as such, an unset one as empty, which leaves the default of the
// class. The backend gives null for one unset in a program loaded or imported.
function specText(value: number | string | boolean | null | undefined): string {
  if (value === undefined || value === null) {
    return "";
  }
  if (typeof value === "boolean") {
    return value ? "yes" : "no";
  }
  return value.toString();
}

export default function ComputationalSpecsEditor({ process, onClose }: Props) {

  const { setComputationalSpecs } = useProgram();

  const [cpus, setCpus] =
    useState(
      (process.computationalSpecs.cpus ?? DEFAULT_COMPUTATIONAL_SPECS.cpus).toString()
    );

  const [mem, setMem] =
    useState(
      (process.computationalSpecs.mem ?? DEFAULT_COMPUTATIONAL_SPECS.mem).toString()
    );

  const [time, setTime] =
    useState(process.computationalSpecs.time ?? DEFAULT_COMPUTATIONAL_SPECS.time);

  // The specifications that the node kind of a process of a resident
  // program reads, besides cpus, mem and time; an empty one leaves the
  // default of its class. None for a process of a general program.
  const residentFields = process.nodeKind ? RESIDENT_SPEC_FIELDS[process.nodeKind] : [];

  const [residentValues, setResidentValues] =
    useState<Record<string, string>>(() =>
      Object.fromEntries(
        residentFields.map(field => [field, specText(process.computationalSpecs[field])])
      )
    );

  const [error, setError] =
    useState<string | null>(null);

  // Checks the numbers typed and, when the engine takes them all or they are
  // blank, sets the specifications on the process and closes the
  // dialog; otherwise shows why, and keeps the dialog open
  function handleSave() {

    // A value changed in silence would run otherwise: Number("0.5") is 0.5,
    // which the engine refuses, and a text that is no number gives NaN
    for (const [text, what] of [[cpus, "CPUs"], [mem, "Memory"]] as const) {
      if (text.trim() !== "" && !/^[1-9][0-9]*$/.test(text.trim())) {
        setError(`${what}: "${text.trim()}" is not a positive whole number.`);
        return;
      }
    }

    const specs: ComputationalSpecs = {
      cpus: cpus.trim() ? Number(cpus) : undefined,
      mem: mem.trim() ? Number(mem) : undefined,
      time: time.trim() ? time : undefined,
    };

    for (const field of residentFields) {
      const text = residentValues[field].trim();
      if (!text) {
        continue;
      }
      if (field === "batch_sched") {
        specs.batch_sched = text;
      } else if (field === "batch_conda_support" || field === "batch_docker_support") {
        specs[field] = text === "yes";
      } else {
        const rule = findSpecNumberRule(field, Number(text));
        if (rule !== null) {
          setError(`${RESIDENT_SPEC_LABELS[field]}: "${text}" is not ${rule}.`);
          return;
        }
        specs[field] = Number(text);
      }
    }

    setComputationalSpecs(process.id, specs);

    onClose();

  }

  return (

    <Dialog title="Computational Specifications" style={{ width: 360, maxHeight: "90vh", overflowY: "auto" }}>

      <label>
        CPUs
      </label>

      <input

        type="number"

        value={cpus}

        onChange={(event) =>
          setCpus(event.target.value)
        }

        style={{
          width: "100%",
        }}

      />

      <label>
        Memory (MB)
      </label>

      <input

        type="number"

        value={mem}

        onChange={(event) =>
          setMem(event.target.value)
        }

        style={{
          width: "100%",
        }}

      />

      <label>
        Time (hh:mm:ss)
      </label>

      <input

        value={time}

        onChange={(event) =>
          setTime(event.target.value)
        }

        style={{
          width: "100%",
        }}

      />

      {residentFields.map(field => (

        <div key={field} style={{ display: "flex", flexDirection: "column", gap: 4 }}>

          <label>
            {RESIDENT_SPEC_LABELS[field]}
          </label>

          {getResidentSpecInput(field) === "yesOrNo" && (

            <select
              value={residentValues[field]}
              onChange={(event) =>
                setResidentValues(current => ({ ...current, [field]: event.target.value }))
              }
              style={{ width: "100%" }}
            >
              <option value="">Default of the class (no)</option>
              <option value="yes">yes</option>
              <option value="no">no</option>
            </select>

          )}

          {getResidentSpecInput(field) === "scheduler" && (

            <select
              value={residentValues[field]}
              onChange={(event) =>
                setResidentValues(current => ({ ...current, [field]: event.target.value }))
              }
              style={{ width: "100%" }}
            >
              <option value="">Default of the class</option>
              {BATCH_SCHEDULERS.map(sched => (
                <option key={sched} value={sched}>{sched}</option>
              ))}
            </select>

          )}

          {getResidentSpecInput(field) === "number" && (

            <input
              type="number"
              min={0}
              value={residentValues[field]}
              placeholder="Default of the class"
              onChange={(event) =>
                setResidentValues(current => ({ ...current, [field]: event.target.value }))
              }
              style={{ width: "100%" }}
            />

          )}

        </div>

      ))}

      <DialogError message={error} />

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

// Takes a field of the specifications of a node; returns the control that
// edits it: a yes or no, a scheduler, or a number.
function getResidentSpecInput(field: string): "yesOrNo" | "scheduler" | "number" {
  if ((YES_OR_NO_SPEC_FIELDS as readonly string[]).includes(field)) {
    return "yesOrNo";
  }
  return field === "batch_sched" ? "scheduler" : "number";
}
