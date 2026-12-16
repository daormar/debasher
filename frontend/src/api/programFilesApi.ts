import { apiFetch } from "./apiFetch";
import { postJson, throwIfFailed } from "./backendRequests";
import { throwIfFileVersionConflict } from "./fileVersionConflict";

export interface FileEntry {
  name: string;
  path: string;
  type: "file" | "dir";
  readonly: boolean;
  children: FileEntry[] | null;
}

interface FileTreeResponse {
  entries: FileEntry[];
}

// A file read, with the file version of what was read (see read_file_version in
// api/routers/program_files.py). `truncated` says that the file has more lines
// than `content` holds, and `replaced` that `content` has a replacement
// character for each byte that is not UTF-8: such a text is never written back
// over the file.
export type FileContent =
  | { kind: "file"; content: string; truncated: boolean; replaced: boolean; version: string }
  | { kind: "binary"; version: string }
  | { kind: "missing" };

// Takes the path of a request that answers with the tree of the home
// directory, its body, and the message of an error without a reason; returns
// the entries of the tree.
async function postForTree(path: string, body: unknown, message: string): Promise<FileEntry[]> {
  const response = await postJson(path, body);
  await throwIfFailed(response, message);
  const { entries }: FileTreeResponse = await response.json();
  return entries;
}

export async function getFileTree(homeDir: string, programName: string): Promise<FileEntry[]> {
  return postForTree("/api/program-files/tree", { homeDir, programName }, "Failed to list program files.");
}

export async function getFileContent(homeDir: string, path: string): Promise<FileContent> {
  const response = await postJson("/api/program-files/content", { homeDir, path });
  await throwIfFailed(response, `Failed to read ${path}.`);
  return response.json();
}

export async function createFolder(
  homeDir: string,
  programName: string,
  path: string
): Promise<FileEntry[]> {
  return postForTree("/api/program-files/mkdir", { homeDir, programName, path }, `Failed to create folder ${path}.`);
}

// Takes a home directory and a relative path; returns the version of the file
// there, without reading the file, or null when there is none.
export async function getFileVersion(homeDir: string, path: string): Promise<string | null> {
  const response = await postJson("/api/program-files/version", { homeDir, path });
  await throwIfFailed(response, `Failed to read the version of ${path}.`);
  const { version } = await response.json();
  return version;
}

interface WriteContentRequest {
  homeDir: string;
  programName: string;
  path: string;
  content: string;
  create: boolean;
  expectedVersion?: string;
}

async function postWriteContent(request: WriteContentRequest): Promise<{ entries: FileEntry[]; version: string | null }> {
  const response = await postJson("/api/program-files/write-content", request);
  await throwIfFileVersionConflict(response);
  await throwIfFailed(response, `Failed to save ${request.path}.`);
  const { entries, version } = await response.json();
  return { entries, version: version ?? null };
}

// Takes a home directory, the program name, a relative path, the content and
// `create`; writes the content there and returns the tree. Without `create`,
// only a file that exists is written; with it, also a new one, with the
// directories above it, as "Add test" and the MCP server do.
export async function writeFileContent(
  homeDir: string,
  programName: string,
  path: string,
  content: string,
  create = false
): Promise<FileEntry[]> {
  const { entries } = await postWriteContent({ homeDir, programName, path, content, create });
  return entries;
}

// Takes a home directory, the program name, the path of a file that exists,
// the content and the version read; writes the content, as the panel's editor
// does, and returns the tree with the version written. Throws a
// FileVersionConflict (see api/fileVersionConflict.ts) when the file holds
// another version.
export async function saveFileContent(
  homeDir: string,
  programName: string,
  path: string,
  content: string,
  expectedVersion: string
): Promise<{ entries: FileEntry[]; version: string | null }> {
  return postWriteContent({ homeDir, programName, path, content, create: false, expectedVersion });
}

export async function deleteEntry(
  homeDir: string,
  programName: string,
  path: string
): Promise<FileEntry[]> {
  return postForTree("/api/program-files/delete", { homeDir, programName, path }, `Failed to delete ${path}.`);
}

export async function moveEntry(
  homeDir: string,
  programName: string,
  srcPath: string,
  dstPath: string
): Promise<FileEntry[]> {
  return postForTree("/api/program-files/move", { homeDir, programName, srcPath, dstPath }, `Failed to move ${srcPath}.`);
}

export async function uploadFiles(
  homeDir: string,
  programName: string,
  path: string,
  files: File[]
): Promise<FileEntry[]> {
  const formData = new FormData();
  formData.set("homeDir", homeDir);
  formData.set("programName", programName);
  formData.set("path", path);
  for (const file of files) {
    formData.append("files", file);
  }

  const response = await apiFetch("/api/program-files/upload", {
    method: "POST",
    body: formData,
  });
  await throwIfFailed(response, "Failed to upload file(s).");
  const { entries }: FileTreeResponse = await response.json();
  return entries;
}
