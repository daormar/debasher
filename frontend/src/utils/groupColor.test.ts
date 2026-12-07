import { describe, expect, it } from "vitest";
import { getGroupColor } from "./groupColor";

describe("getGroupColor", () => {
  it("returns an hsl() color string", () => {
    expect(getGroupColor("my-group")).toMatch(/^hsl\(\d+, 65%, 45%\)$/);
  });

  it("is deterministic for the same input", () => {
    expect(getGroupColor("my-group")).toBe(getGroupColor("my-group"));
  });

  it("never takes a hue near the blue of a selected canvas node", () => {
    for (let i = 0; i < 2000; i++) {
      const hue = Number(getGroupColor(`group-${i}`).match(/^hsl\((\d+),/)![1]);
      expect(Math.abs(hue - 214)).toBeGreaterThanOrEqual(30);
    }
  });

  it("gives different groups different hues (in general)", () => {
    expect(getGroupColor("group-a")).not.toBe(getGroupColor("group-b"));
  });
});
