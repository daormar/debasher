import { describe, expect, it } from "vitest";
import { formatPathInspection } from "./executionApi";

describe("formatPathInspection", () => {
  it("shows a file's content and a directory's listing", () => {
    expect(formatPathInspection("/d/f", { kind: "file", content: "a\nb\n" })).toBe("a\nb\n");
    expect(formatPathInspection("/d", { kind: "directory", entries: ["f", "sub/"] })).toBe("f\nsub/");
    expect(formatPathInspection("/d", { kind: "directory", entries: [] })).toBe("(empty directory)");
  });

  it("says why neither is shown", () => {
    expect(formatPathInspection("/d/b", { kind: "binary" }))
      .toBe("Warning: /d/b looks like a binary file. Content not shown.");
    expect(formatPathInspection("/nope", { kind: "missing" }))
      .toBe("Nothing to show at /nope: it does not exist, or is not a regular file or a directory.");
    expect(formatPathInspection("/closed", { kind: "unreadable", content: "Could not read /closed: Permission denied" }))
      .toBe("Could not read /closed: Permission denied");
  });
});
