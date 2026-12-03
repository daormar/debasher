import { useState } from "react";
import Dialog, { DialogButtons } from "./Dialog";
import DirectoryBrowser, { DIRECTORY_DIALOG_SIZE } from "./DirectoryBrowser";

interface Props {
  // Directory to open the browser at; falsy/invalid falls back to the
  // server's home directory (see api/routers/fs_browse.py).
  initialPath: string;
  // Case-insensitive suffix filter, e.g. [".sh"].
  fileExtensions?: string[];
  onSelect: (path: string) => void;
  onClose: () => void;
}

// Standalone "pick a file" dialog: a modal wrapper around
// DirectoryBrowser in "files" mode, with its own Select/Cancel step.
// See DirectoryBrowserModal for the directory-picking equivalent.
export default function FileBrowserModal({
  initialPath,
  fileExtensions,
  onSelect,
  onClose,
}: Props) {

  const [selectedPath, setSelectedPath] =
    useState<string | null>(null);

  return (

    <Dialog title="Select a file" style={DIRECTORY_DIALOG_SIZE}>

      <DirectoryBrowser
        initialPath={initialPath}
        mode="files"
        fileExtensions={fileExtensions}
        onPathChange={setSelectedPath}
      />

      <DialogButtons>

        <button onClick={onClose}>
          Cancel
        </button>

        <button
          onClick={() => selectedPath && onSelect(selectedPath)}
          disabled={!selectedPath}
        >
          Select this file
        </button>

      </DialogButtons>

    </Dialog>

  );

}
