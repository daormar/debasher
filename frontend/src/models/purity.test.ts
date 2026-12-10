import { describe, expect, it } from "vitest";

// The source of every file of models/ but the tests, by path
const SOURCES = import.meta.glob<string>(["./*.ts", "!./*.test.ts"], { query: "?raw", import: "default", eager: true });

// What a model must not import: React, and the parts of the frontend that
// depend on React or send requests to the backend
const FORBIDDEN = /from\s+["'](react(-dom)?(\/[^"']*)?|@xyflow\/[^"']*|\.\.\/(api|storage|store|components|adapters)\/[^"']*)["']/g;

describe("the models of the frontend", () => {

  it("import neither React nor the clients of the backend, so that the MCP server can import them", () => {
    const offending: string[] = [];
    for (const [path, source] of Object.entries(SOURCES)) {
      for (const match of source.matchAll(FORBIDDEN)) {
        offending.push(`${path}: ${match[1]}`);
      }
    }

    expect(Object.keys(SOURCES).length).toBeGreaterThan(20);
    expect(offending).toEqual([]);
  });

});
