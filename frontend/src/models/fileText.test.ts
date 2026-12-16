// @vitest-environment node
import { describe, expect, it } from "vitest";

import { describeUneditableText, findLineEnds, toEditedText, toFileText } from "./fileText";

describe("the line ends of a file", () => {

  it.each([
    ["one line", "\n"],
    ["a\nb\n", "\n"],
    ["a\r\nb\r\n", "\r\n"],
    ["a\r\nb\n", "mixed"],
    ["a\rb", "mixed"],
    ["a\r\nb\rc", "mixed"],
  ])("of %j are %j", (text, lineEnds) => {
    expect(findLineEnds(text)).toBe(lineEnds);
  });

  it.each(["a\nb\n", "a\r\nb\r\n"])("come back once %j is edited", text => {
    const edited = toEditedText(text);

    expect(edited).toBe("a\nb\n");
    expect(toFileText(edited, findLineEnds(text))).toBe(text);
  });

});

describe("describeUneditableText", () => {

  const read = { truncated: false, replaced: false, lineEnds: "\n" as const };

  it("says nothing of a file that the panel can edit, whatever its line ends", () => {
    expect(describeUneditableText(read, false)).toBeNull();
    expect(describeUneditableText({ ...read, lineEnds: "\r\n" }, false)).toBeNull();
  });

  it("says why a save would lose something, with what to do", () => {
    expect(describeUneditableText({ ...read, truncated: true }, false)).toMatch(/too long.*another editor/);
    expect(describeUneditableText({ ...read, replaced: true }, false)).toMatch(/not UTF-8.*another editor/);
    expect(describeUneditableText({ ...read, lineEnds: "mixed" }, false)).toMatch(/line ends.*another editor/);
  });

  it("suggests no other editor for a file that every save writes again", () => {
    expect(describeUneditableText({ ...read, truncated: true }, true)).toMatch(/too long/);
    expect(describeUneditableText({ ...read, truncated: true }, true)).not.toMatch(/editor/);
    expect(describeUneditableText({ ...read, replaced: true }, true)).toBeNull();
  });

});
