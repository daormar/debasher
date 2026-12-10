import Dialog, { DialogButtons } from "./Dialog";

interface Props {
  // Whether the output directory has a launch record; with one, the program
  // differs from it, or a launch since then did not end well or came from
  // outside the web UI; with none, the web UI cannot tell which program
  // produced the program state.
  hasLaunchRecord: boolean;
  // Whether the program declares a durability mode other than the one of
  // the launch that left the state: the engine refuses to resume it, so
  // only a fresh start is offered (see "The non-durable mode" in
  // doc/design_doc_resident.md).
  durabilityChanged: boolean;
  onResume: () => void;
  onStartAfresh: () => void;
  onCancel: () => void;
}

// Takes what the launch record says and what to do on each answer; asks,
// for "Run program" on a resident program whose output directory holds
// program state that the program as it is now may not resume correctly,
// whether to resume it, start afresh or cancel (see "The directories of a
// resident program" in doc/design_doc_webui.md).
export default function LaunchRecordDialog({
  hasLaunchRecord,
  durabilityChanged,
  onResume,
  onStartAfresh,
  onCancel,
}: Props) {

  return (

    <Dialog title="Resume the program state?" style={{ width: "60%", maxWidth: 520, fontSize: 14 }}>

      <p style={{ margin: 0 }}>
        {hasLaunchRecord
          ? "The program state in the output directory may come from another " +
            "program: the program has changed since its last launch from the " +
            "web UI, or a launch since then did not end well or came from " +
            "outside the web UI."
          : "The output directory holds program state, but no launch record: " +
            "the web UI cannot tell which program produced it, as when it " +
            "comes from a run launched outside the web UI."}
      </p>

      {durabilityChanged ? (
        <p style={{ margin: 0 }}>
          The durability mode of the program changed since then. A program
          does not change its mode over the state of a run: the engine
          refuses the launch until the program state is reset, so only a
          fresh start is offered.
        </p>
      ) : (
        <p style={{ margin: 0 }}>
          A node resumes from its checkpoint and replays its input log with the
          code that it has now: a changed restore_node_state may not read an old
          node state, a changed process_data replays the input log to another
          result, and a change of the command line options, such as the number
          of tasks of an array, needs a fresh start.
        </p>
      )}

      <DialogButtons>

        <button onClick={onCancel}>
          Cancel
        </button>

        <button onClick={onStartAfresh}>
          Reset the program state and start afresh
        </button>

        {!durabilityChanged && (
          <button onClick={onResume}>
            Resume with this program
          </button>
        )}

      </DialogButtons>

    </Dialog>

  );

}
