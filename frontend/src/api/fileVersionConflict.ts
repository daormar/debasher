import { readConflictDetail } from "./backendRequests";

// A save of a user file was refused because the file holds another file
// version than the one the save names: someone else wrote the file since it
// was read (see "Reserved names and user files" in doc/design_doc_webui.md).
// `version` is the one it holds, null when the file is gone.
export class FileVersionConflict extends Error {
  readonly version: string | null;

  constructor(message: string, version: string | null) {
    super(message);
    this.version = version;
  }
}

// The code of the conflict in the detail of the backend's answer (see
// api/routers/program_files.py).
const FILE_VERSION_CONFLICT_CODE = "file-version";

// Takes an answer of the backend; returns nothing, and throws a
// FileVersionConflict, with the message and the file version on disk (null
// when the file is gone), when the answer is the conflict (409) of a write
// refused for the file version.
export async function throwIfFileVersionConflict(response: Response): Promise<void> {
  const conflict = await readConflictDetail(response, FILE_VERSION_CONFLICT_CODE);
  if (conflict !== null) {
    throw new FileVersionConflict(String(conflict.message), conflict.version as string | null);
  }
}
