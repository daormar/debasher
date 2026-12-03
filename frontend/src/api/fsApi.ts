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

// Lists the immediate contents of `path` (the server's home directory
// when omitted), for a filesystem-browser picker.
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
