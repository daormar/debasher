import type { Program } from "../models/program";
import LoadProgramDialog from "./LoadProgramDialog";

interface Props {
  onAdd: (loaded: Program, loadedDir: string) => void;
  onClose: () => void;
}

export default function AddProgramDialog({ onAdd, onClose }: Props) {

  function handleLoad(loaded: Program, loadedDir: string) {
    onAdd(loaded, loadedDir);
    onClose();
  }

  return (
    <LoadProgramDialog title="Add program" actionLabel="Add" onLoad={handleLoad} onClose={onClose}>
      <p style={{ margin: 0, fontSize: 13, color: "#555" }}>
        Adds every process from a previously-saved program into this one,
        as a group generated via debasher::add_debasher_program.
      </p>
    </LoadProgramDialog>
  );

}
