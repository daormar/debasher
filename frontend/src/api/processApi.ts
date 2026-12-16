import type { ProcessInfo } from "../models/process";
import type { NodeHookPart, NodeInfo, SuggestedNode } from "../models/node";
import { postJson, throwIfFailed } from "./backendRequests";

// Takes a name; returns why the engine would refuse it as the name of a
// process, a clause that follows '"<name>" cannot name a process: ', or null
// when the engine would take it. Throws when the backend does not answer.
export async function fetchProcessNameProblem(name: string): Promise<string | null> {
  const response = await postJson("/api/processes/validate-name", { name });
  await throwIfFailed(response, `Failed to validate process name (${response.status})`);
  const { problem } = await response.json();
  return problem ?? null;
}

export async function suggestProcessNames(
  preamble: string,
  envVars: Record<string, string>
): Promise<string[]> {
  const response = await postJson("/api/processes/suggest-names", { preamble, envVars });
  await throwIfFailed(response, `Failed to suggest process names (${response.status})`);
  const { names } = await response.json();
  return names;
}

export async function getProcessInfo(
  preamble: string,
  envVars: Record<string, string>,
  name: string
): Promise<ProcessInfo | null> {
  const response = await postJson("/api/processes/get-info", { preamble, envVars, name });
  await throwIfFailed(response, `Failed to get process info (${response.status})`);
  const { info } = await response.json();
  return info;
}

export async function suggestNodes(
  preamble: string,
  envVars: Record<string, string>
): Promise<SuggestedNode[]> {
  const response = await postJson("/api/processes/suggest-nodes", { preamble, envVars });
  await throwIfFailed(response, `Failed to suggest nodes (${response.status})`);
  const { nodes } = await response.json();
  return nodes;
}

// Takes a preamble, the environment variables and the name of a node that a
// module of the preamble defines; returns the node, to add it to a resident
// program. Throws an Error for a node that the web UI cannot hold, whose
// message says why, line by line.
export async function getNodeInfo(
  preamble: string,
  envVars: Record<string, string>,
  name: string
): Promise<NodeInfo> {
  const response = await postJson("/api/processes/get-node-info", { preamble, envVars, name });
  await throwIfFailed(response, `status ${response.status}`);
  const { info } = await response.json();
  return info;
}

// Takes a node kind; returns the code of the hooks that a node of it inherits
// from its class of the runtime library, by field of NodeCode, none for an
// FBPProcess, or why it could not be read. The node code editor shows each one
// read only next to its hook.
export async function getInheritedHooks(
  kind: string
): Promise<{ hooks: Partial<Record<NodeHookPart, string>>; error: string | null }> {
  const response = await postJson("/api/processes/inherited-hooks", { kind });
  await throwIfFailed(response, `status ${response.status}`);
  return response.json();
}

// Takes a node kind; returns the reference of the runtime library that the
// code prompt of a node of it carries, or why it could not be read.
export async function getNodeReference(
  kind: string
): Promise<{ reference: string; error: string | null }> {
  const response = await postJson("/api/processes/node-reference", { kind });
  await throwIfFailed(response, `status ${response.status}`);
  return response.json();
}
