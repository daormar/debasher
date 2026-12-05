import { describe, expect, it } from "vitest";
import { computeBackEdgeRoute, computeLabelStub, computeTaperedBand } from "./edgeRoutes";

describe("computeBackEdgeRoute", () => {
  it("goes down, out to the lane, up, and in to the target from above", () => {
    expect(computeBackEdgeRoute(10, 200, 50, 0, { detourX: 300 })).toEqual([
      [10, 200],
      [10, 224],
      [300, 224],
      [300, -24],
      [50, -24],
      [50, 0],
    ]);
  });

  it("sets apart the edges of ports further left", () => {
    const [, down, out] = computeBackEdgeRoute(10, 200, 50, 0, { detourX: 300, sourceLeftRank: 1, targetLeftRank: 1 });
    expect(down).toEqual([10, 238]);
    expect(out[0]).toBe(340);
  });
});

describe("computeTaperedBand", () => {
  it("is the wedge between both ends on a straight route", () => {
    expect(computeTaperedBand([[0, 0], [0, 100]], 1.5, 6)).toEqual([
      [-1.5, 0],
      [-6, 100],
      [6, 100],
      [1.5, 0],
    ]);
  });

  it("widens with the length run, and meets at the miter point of a corner", () => {
    // Down 10, then right 10: half-width 2 at the corner, halfway.
    const band = computeTaperedBand([[0, 0], [0, 10], [10, 10]], 1, 3);
    expect(band).toEqual([
      [-1, 0],
      [-2, 12],
      [10, 13],
      [10, 7],
      [2, 8],
      [1, 0],
    ]);
  });

  it("drops a point that repeats the one before it", () => {
    expect(computeTaperedBand([[0, 0], [0, 0], [0, 100]], 1.5, 6)).toEqual(computeTaperedBand([[0, 0], [0, 100]], 1.5, 6));
  });
});

describe("computeLabelStub", () => {
  it("runs up from an input and down from an output", () => {
    expect(computeLabelStub(10, 100, "top")).toEqual({ line: [[10, 100], [10, 86]], ring: [10, 83.5], textAt: [10, 78] });
    expect(computeLabelStub(10, 100, "bottom")).toEqual({ line: [[10, 100], [10, 114]], ring: [10, 116.5], textAt: [10, 122] });
  });

  it("leaves its handle straight before it bends sideways", () => {
    const { line, ring } = computeLabelStub(10, 100, "top", -12);
    expect(line).toEqual([[10, 100], [10, 96], [-2, 92], [-2, 86]]);
    expect(ring[0]).toBe(-2);
  });
});
