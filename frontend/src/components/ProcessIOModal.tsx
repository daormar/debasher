import { useState } from "react";

import type { FanoutFamily, OptionChannel, ProgramOption } from "../models/option";
import Dialog, { DialogButtons } from "./Dialog";

interface Props {
  processName: string;
  // Every option except fromProcessSpec ones: a resource spec (cpus,
  // mem, ...), not a process input/output (see the "Specifications"
  // inspector section for those). See ProgramCanvas's fetchProcessIO
  // for why this isn't filtered by commandLine instead.
  options: ProgramOption[];
  // {label: resolved value}, from the process's own ".opts" file (see
  // getProcessResolvedOptions): empty when the program hasn't been
  // run yet, in which case each option falls back to its own
  // (possibly unresolved, e.g. a "[proc;opt]" connection sentinel or a
  // shared-dir/fifo name rather than its real path) model value.
  resolvedValues: Record<string, string>;
  // Fanout/fanin option families too large to expand inline (see
  // expandFanoutOptions and MAX_FANOUT_INLINE in models/fanoutExpansion.ts), shown as
  // their own row instead, which shows one index at a time.
  families: FanoutFamily[];
  // The option channel through which the data of each option gets to the
  // process (see getDeliveryChannel), by option id, as ProgramCanvas's
  // fetchProcessIO found it: a connected input's own channel is "none",
  // whatever the channel of the output it reads.
  deliveryChannels: Map<string, OptionChannel>;
  isViewPending: boolean;
  onViewPath: (option: ProgramOption, resolvedValue: string) => void;
  onClose: () => void;
}

// Takes the option of a row and the delivery channel of each option, by id;
// returns the option channel through which the data of the row arrives: that of
// its option, or, for a row of a fanout family, that of its family.
function rowChannel(option: ProgramOption, deliveryChannels: Map<string, OptionChannel>): OptionChannel {
  return deliveryChannels.get(option.id)
    // A row of a family has the id "<family id>:<index>" (see
    // expandFanoutOptions in models/fanoutExpansion.ts)
    ?? deliveryChannels.get(option.id.replace(/:\d+$/, ""))
    ?? option.channel;
}

// Takes an option and the delivery channel of each option, by id; returns
// whether its value can be opened: a file or a directory by its data type, or
// by its channel (a value descriptor, a shared directory, the output directory
// of the process), never a FIFO.
function optionHasPathButton(option: ProgramOption, deliveryChannels: Map<string, OptionChannel>): boolean {
  const channel = rowChannel(option, deliveryChannels);
  // Reading a FIFO would take its data from its reader, or block
  if (channel === "fifo") {
    return false;
  }
  // A value descriptor is a regular file that holds the value, whatever the
  // data type of that value; a shared directory and the output directory of
  // the process always name a directory
  return option.dataType === "file" || option.dataType === "dir" ||
    channel === "value_desc" || channel === "shared_dir" || channel === "process_outdir";
}

// Mirrors ProgramOptionsEditor's ("Run" > "Set program options") own
// per-option layout (label above value) for a consistent look
// between the two option-inspecting modals.
function OptionRow({
  option,
  resolvedValue,
  deliveryChannels,
  isViewPending,
  onViewPath,
}: {
  option: ProgramOption;
  resolvedValue: string;
  deliveryChannels: Map<string, OptionChannel>;
  isViewPending: boolean;
  onViewPath: (option: ProgramOption, resolvedValue: string) => void;
}) {

  return (

    <div key={option.id}>

      <label style={{ fontSize: 14 }}>
        {option.label}
      </label>

      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>

        <span
          style={{
            flex: 1,
            fontFamily: "ui-monospace, Consolas, monospace",
            fontSize: 13,
            overflowWrap: "anywhere",
            color: resolvedValue ? "inherit" : "#888",
          }}
        >
          {resolvedValue || "(no value)"}
        </span>

        {optionHasPathButton(option, deliveryChannels) && resolvedValue && (
          <button
            onClick={() => onViewPath(option, resolvedValue)}
            disabled={isViewPending}
          >
            View
          </button>
        )}

      </div>

      {option.description && (
        <div style={{ fontSize: 12, color: "#888" }}>
          {option.description}
        </div>
      )}

    </div>

  );

}

// A fanout/fanin family too large to expand inline: same layout as
// OptionRow, with an index field (and buttons to step through the
// indices) above the resolved value of the option of that index, so one
// row shows the whole family one index at a time.
function FanoutFamilyRow({
  family,
  resolvedValues,
  deliveryChannels,
  isViewPending,
  onViewPath,
}: {
  family: FanoutFamily;
  resolvedValues: Record<string, string>;
  deliveryChannels: Map<string, OptionChannel>;
  isViewPending: boolean;
  onViewPath: (option: ProgramOption, resolvedValue: string) => void;
}) {

  const [draft, setDraft] = useState("0");

  const draftIndex = Number(draft);
  const isValidIndex = draft.trim() !== "" && Number.isInteger(draftIndex) &&
    draftIndex >= 0 && draftIndex < family.count;

  // The row of the index, with the id "<family id>:<index>" that rowChannel
  // maps back to its family
  const label = `${family.baseLabel}${draftIndex}`;
  const option = { ...family.option, id: `${family.option.id}:${draftIndex}`, label };
  const resolvedValue = isValidIndex ? resolvedValues[label] ?? "" : "";

  function step(delta: number) {
    const from = isValidIndex ? draftIndex : 0;
    setDraft(String(Math.min(family.count - 1, Math.max(0, from + delta))));
  }

  return (

    <div key={family.option.id}>

      <label style={{ fontSize: 14 }}>
        {family.option.label}
      </label>

      <div style={{ display: "flex", alignItems: "center", gap: 4, fontSize: 13 }}>

        <span style={{ color: "#555" }}>
          Index
        </span>

        <input
          type="number"
          min={0}
          max={family.count - 1}
          value={draft}
          onChange={event => setDraft(event.target.value)}
          aria-label={`${family.option.label} index`}
          style={{ width: 72 }}
        />

        <button
          onClick={() => step(-1)}
          disabled={isValidIndex && draftIndex === 0}
          aria-label="Previous index"
        >
          ‹
        </button>

        <button
          onClick={() => step(1)}
          disabled={isValidIndex && draftIndex === family.count - 1}
          aria-label="Next index"
        >
          ›
        </button>

        <span style={{ color: "#888" }}>
          of 0 to {(family.count - 1).toLocaleString()}
        </span>

      </div>

      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>

        <span
          style={{
            flex: 1,
            fontFamily: isValidIndex ? "ui-monospace, Consolas, monospace" : "inherit",
            fontSize: 13,
            overflowWrap: "anywhere",
            color: resolvedValue ? "inherit" : "#888",
          }}
        >
          {isValidIndex ? `${label}: ${resolvedValue || "(no value)"}` : "(no such index)"}
        </span>

        {optionHasPathButton(option, deliveryChannels) && resolvedValue && (
          <button
            onClick={() => onViewPath(option, resolvedValue)}
            disabled={isViewPending}
          >
            View
          </button>
        )}

      </div>

      {family.option.description && (
        <div style={{ fontSize: 12, color: "#888" }}>
          {family.option.description}
        </div>
      )}

    </div>

  );

}

function OptionSection({
  title,
  options,
  families,
  resolvedValues,
  deliveryChannels,
  isViewPending,
  onViewPath,
}: {
  title: string;
  options: ProgramOption[];
  families: FanoutFamily[];
  resolvedValues: Record<string, string>;
  deliveryChannels: Map<string, OptionChannel>;
  isViewPending: boolean;
  onViewPath: (option: ProgramOption, resolvedValue: string) => void;
}) {

  if (options.length === 0 && families.length === 0) {
    return null;
  }

  return (

    <>

      <h4 style={{ margin: "8px 0 0" }}>
        {title}
      </h4>

      {options.map(option => (
        <OptionRow
          key={option.id}
          option={option}
          resolvedValue={resolvedValues[option.label] ?? option.value}
          deliveryChannels={deliveryChannels}
          isViewPending={isViewPending}
          onViewPath={onViewPath}
        />
      ))}

      {families.map(family => (
        <FanoutFamilyRow
          key={family.option.id}
          family={family}
          resolvedValues={resolvedValues}
          deliveryChannels={deliveryChannels}
          isViewPending={isViewPending}
          onViewPath={onViewPath}
        />
      ))}

    </>

  );

}

export default function ProcessIOModal({
  processName,
  options,
  resolvedValues,
  families,
  deliveryChannels,
  isViewPending,
  onViewPath,
  onClose,
}: Props) {

  const inputs = options.filter(o => o.direction === "input");
  const outputs = options.filter(o => o.direction === "output");

  const inputFamilies = families.filter(f => f.option.direction === "input");
  const outputFamilies = families.filter(f => f.option.direction === "output");

  return (

    <Dialog title={`${processName}: inputs and outputs`} style={{ width: "80%", maxWidth: 800 }}>

      <div
        style={{
          maxHeight: "60vh",
          overflow: "auto",
          display: "flex",
          flexDirection: "column",
          gap: 4,
        }}
      >

        {inputs.length === 0 && outputs.length === 0 &&
         inputFamilies.length === 0 && outputFamilies.length === 0 ? (

          <p style={{ fontSize: 14, color: "#666" }}>
            No command-line options declared.
          </p>

        ) : (

          <>

            <OptionSection
              title="Input"
              options={inputs}
              families={inputFamilies}
              resolvedValues={resolvedValues}
              deliveryChannels={deliveryChannels}
              isViewPending={isViewPending}
              onViewPath={onViewPath}
            />

            <OptionSection
              title="Output"
              options={outputs}
              families={outputFamilies}
              resolvedValues={resolvedValues}
              deliveryChannels={deliveryChannels}
              isViewPending={isViewPending}
              onViewPath={onViewPath}
            />

          </>

        )}

      </div>

      <DialogButtons>

        <button onClick={onClose}>
          Close
        </button>

      </DialogButtons>

    </Dialog>

  );

}
