import { postJson, throwIfFailed } from "./backendRequests";

export interface FsEntry {
  name: string;
  path: string;
  type: "dir" | "file";
}

export interface ListDirsResult {
  path: string;
  parent: string | null;
  entries: FsEntry[];
}

export interface ListDirsOptions {
  // Include files alongside directories, for a file picker.
  // Directories are always listed regardless of this flag.
  includeFiles?: boolean;
  // Only meaningful with includeFiles: case-insensitive suffix filter
  // (e.g. [".sh"]) applied to files, not directories.
  extensions?: string[];
}

// Takes a path, the home directory of the server when it is blank, and whether
// files are listed too, with which extensions; returns what the directory
// holds, for a dialog that browses directories. Throws what the backend
// answers when it refuses.
export async function listDirs(
  path: string,
  options: ListDirsOptions = {}
): Promise<ListDirsResult> {
  const response = await postJson("/api/fs/list-dirs", {
    path,
    includeFiles: options.includeFiles ?? false,
    extensions: options.extensions ?? null,
  });
  await throwIfFailed(response, "Failed to list directories.");
  return response.json();
}
