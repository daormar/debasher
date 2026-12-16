import type { Durability, Program, ProgramType } from "../models/program";
import { DEFAULT_SCHEDULER } from "../models/program";
import { layoutProcesses } from "../models/programLayout";
import { postJson, readErrorDetail } from "../api/backendRequests";
import { throwIfDigestConflict } from "../api/digestConflict";

// Takes a program and the directory to save it into; saves it there and
// returns the digest of the artifact written. Throws a DigestConflict when
// someone else saved the program since it was loaded.
export async function saveProgram(
  program: Program,
  homeDir: string
): Promise<{ digest: string }> {
  const response = await postJson("/api/programs/save", { homeDir, program });

  await throwIfDigestConflict(response);

  if (!response.ok) {
    throw new Error(`Failed to save program: ${await readErrorDetail(response)}`);
  }

  const { digest } = await response.json();
  return { digest };
}

// Takes a home directory; returns the digest of the program saved there,
// without loading it, or null when there is none.
export async function getProgramDigest(homeDir: string): Promise<string | null> {
  const response = await postJson("/api/programs/digest", { homeDir });

  if (!response.ok) {
    throw new Error(`Failed to read the digest of the program: ${await readErrorDetail(response)}`);
  }

  const { digest } = await response.json();
  return digest;
}

// The directory holds no program to load, neither an artifact nor the
// program metadata of before it.
export class NoSavedProgram extends Error {}

export async function loadProgram(homeDir: string): Promise<Program> {
  const response = await postJson("/api/programs/load", { homeDir });

  if (response.status === 404) {
    throw new NoSavedProgram(`Failed to load program: ${await readErrorDetail(response)}`);
  }

  if (!response.ok) {
    throw new Error(`Failed to load program: ${await readErrorDetail(response)}`);
  }

  return response.json();
}

// Takes the path of a module and the DEBASHER_MOD_DIR to read it with; returns
// the program, with its processes placed in layers by their connections, since
// a module says nothing of positions (see layoutProcesses). Throws what the
// backend answers when it refuses the module.
export async function importProgram(
  scriptPath: string,
  debasherModDir: string
): Promise<Program> {
  const response = await postJson("/api/programs/import", { scriptPath, debasherModDir });

  if (!response.ok) {
    throw new Error(`Failed to import program: ${await readErrorDetail(response)}`);
  }

  return layoutProcesses(await response.json());
}

// Takes a program; returns the names of the shared directories it reaches,
// its own and those of the modules that its preamble loads. Throws, with the
// reason, when the engine cannot read those modules.
export async function getReachableSharedDirs(
  program: Program
): Promise<string[]> {
  const response = await postJson("/api/programs/reachable-shared-dirs", { program });

  if (!response.ok) {
    throw new Error(`Failed to get the shared directories: ${await readErrorDetail(response)}`);
  }

  const { sharedDirs } = await response.json();
  return sharedDirs;
}

export async function getAllEnvVars(
  program: Program
): Promise<Record<string, string>> {
  const response = await postJson("/api/programs/all-envvars", { program });

  if (!response.ok) {
    throw new Error(`Failed to get all env vars: ${await readErrorDetail(response)}`);
  }

  const { envVars } = await response.json();
  return envVars;
}

// Takes a name, a program type and a durability mode; returns a new program
// with nothing in it, which is not on disk until the user saves it.
export function createEmptyProgram(
  name: string,
  programType: ProgramType = "general",
  durability: Durability = "durable",
): Program {
  return {
    id: crypto.randomUUID(),
    name,
    programType,
    durability,
    description: "",
    preamble: "",
    envVars: {},
    homeDir: "",
    outputDir: "",
    importDir: "",
    digest: "",
    // Matches ExecutionOptionsEditor's own displayed default, so a
    // program that's run without ever opening that dialog still gets
    // a real --sched value instead of an empty one.
    executionOptions: { scheduler: DEFAULT_SCHEDULER },
    programOptions: {},
    sharedDirs: [],
    seqProcesses: [],
    processes: [],
    edges: [],
  };
}
