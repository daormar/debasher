// @vitest-environment node
import { fileURLToPath } from "node:url";
import { build } from "vite";
import { expect, it } from "vitest";

// Builds with the configuration file `config` (relative to frontend/),
// writing nothing, and returns the text of each file of the build by name.
async function buildFiles(config: string): Promise<Map<string, string>> {
  const frontend = fileURLToPath(new URL("../..", import.meta.url));
  const result = await build({
    configFile: `${frontend}/${config}`,
    ...(config === "vite.config.ts" ? { root: frontend } : {}),
    logLevel: "silent",
    build: { write: false },
  });
  const files = new Map<string, string>();
  for (const { output } of [result].flat() as { output: { fileName: string; type: string; code?: string; source?: unknown }[] }[]) {
    for (const file of output) {
      files.set(file.fileName, file.type === "chunk" ? file.code ?? "" : String(file.source));
    }
  }
  return files;
}

// The names of the packages that `licenses`, the text of a file of licenses,
// lists with no text of their license.
function findPackagesWithoutText(licenses: string): string[] {
  const [, ...sections] = licenses.split(/^## (?=\S+ - \d)/m);
  return sections
    .filter((section) => section.slice(section.indexOf("\n")).trim() === "")
    .map((section) => section.slice(0, section.indexOf(" - ")));
}

it("builds the page as a single file, beside the licenses of the packages it bundles", async () => {
  const files = await buildFiles("vite.config.ts");

  expect([...files.keys()].sort()).toEqual(["index.html", "third_party_licenses_web.md"]);
  const licenses = files.get("third_party_licenses_web.md");
  for (const name of ["react", "react-dom", "@xyflow/react", "@xterm/xterm", "@codemirror/state"]) {
    expect(licenses).toContain(`\n## ${name} - `);
  }
  // Their text is in public/third_party_licenses_uiw.md
  expect(findPackagesWithoutText(licenses ?? "")).toEqual(
    ["@uiw/codemirror-extensions-basic-setup", "@uiw/react-codemirror"]);
}, 60_000);

it("builds the MCP server beside the licenses of the packages it bundles", async () => {
  const files = await buildFiles("mcp/vite.config.ts");

  expect([...files.keys()].sort()).toEqual(["debasher_mcp.mjs", "third_party_licenses_mcp.md"]);
  const licenses = files.get("third_party_licenses_mcp.md");
  for (const name of ["@modelcontextprotocol/sdk", "zod"]) {
    expect(licenses).toContain(`\n## ${name} - `);
  }
  expect(findPackagesWithoutText(licenses ?? "")).toEqual([]);
}, 60_000);
