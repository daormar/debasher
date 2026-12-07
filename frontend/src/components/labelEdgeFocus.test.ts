import { describe, expect, it } from "vitest";

import { showsGhost, type LabelEdgeFocus } from "./labelEdgeFocus";

const nowhere: LabelEdgeFocus = { hover: null, setHover: () => {}, selectedProcessId: null };

const edge = { id: "e1", source: "a", target: "b", sourceKey: "a:out", selected: false };

describe("showsGhost", () => {

  it("draws no ghost while the edge has no attention", () => {
    expect(showsGhost(nowhere, edge)).toBe(false);
    expect(showsGhost({ ...nowhere, hover: { edgeId: "e2" } }, edge)).toBe(false);
    expect(showsGhost({ ...nowhere, hover: { sourceKey: "c:out" } }, edge)).toBe(false);
    expect(showsGhost({ ...nowhere, selectedProcessId: "c" }, edge)).toBe(false);
  });

  it("draws the ghost of a selected edge", () => {
    expect(showsGhost(nowhere, { ...edge, selected: true })).toBe(true);
  });

  it("draws the ghost while the target stub of the edge is under the pointer", () => {
    expect(showsGhost({ ...nowhere, hover: { edgeId: "e1" } }, edge)).toBe(true);
  });

  it("draws the ghost of every edge of an output while its source stub is under the pointer", () => {
    const sibling = { ...edge, id: "e2", target: "c" };
    const focus = { ...nowhere, hover: { sourceKey: "a:out" } };
    expect(showsGhost(focus, edge)).toBe(true);
    expect(showsGhost(focus, sibling)).toBe(true);
  });

  it("draws the ghost while its source or its target is the selected process", () => {
    expect(showsGhost({ ...nowhere, selectedProcessId: "a" }, edge)).toBe(true);
    expect(showsGhost({ ...nowhere, selectedProcessId: "b" }, edge)).toBe(true);
  });

});
