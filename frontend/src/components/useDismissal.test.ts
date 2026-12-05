import { act, renderHook } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { useDismissal } from "./useDismissal";

describe("useDismissal", () => {

  it("hides a message until what it shows changes, and not when it shows the same again later", () => {
    const { result, rerender } = renderHook(({ shown }) => useDismissal(shown), { initialProps: { shown: "running" } });
    expect(result.current[0]).toBe(false);

    act(() => result.current[1]());
    expect(result.current[0]).toBe(true);

    rerender({ shown: "finished" });
    expect(result.current[0]).toBe(false);

    rerender({ shown: "running" });
    expect(result.current[0]).toBe(false);
  });

});
