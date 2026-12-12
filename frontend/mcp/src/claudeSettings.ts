import type { Tool } from "./tools";

// The name under which debasher_claude gives the MCP server to Claude Code,
// which names its tools mcp__<server>__<tool>.
export const SERVER_NAME = "debasher";

export interface ClaudeSettings {
  permissions: {
    allow: string[];
    ask: string[];
    deny: string[];
  };
}

// Takes the MCP tools; returns the settings of Claude Code that debasher_claude
// passes: the permissions of each tool, from what its annotations say it does,
// and the local state of the editor denied to the tools of Claude Code that
// edit files.
export function buildClaudeSettings(tools: Tool[]): ClaudeSettings {
  const toRuleName = (tool: Tool) => `mcp__${SERVER_NAME}__${tool.name}`;
  // A tool in neither list, which edits the program or runs its code, is
  // left to Claude Code, which asks until the user allows it
  return {
    permissions: {
      // Changes nothing and runs no code of the program: no need to ask
      allow: tools.filter(tool => tool.annotations.readOnlyHint).map(toRuleName),
      // Deletes or stops something: asks every time, even once the user chose
      // to always allow it, since an "ask" rule wins over an "allow" one
      ask: tools.filter(tool => tool.annotations.destructiveHint).map(toRuleName),
      // Only the backend writes the local state of the editor; the topology
      // file and the process files are ordinary files, which the editor
      // guards with the digest. A command of Bash is not covered, but Claude
      // Code asks before running one
      deny: ["Edit(**/.debasher/**)"],
    },
  };
}
