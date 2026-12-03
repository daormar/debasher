import { describe, expect, it } from "vitest";
import { getResidentProcessStatus } from "./processStatus";

describe("getResidentProcessStatus", () => {
  it("shows UNFINISHED_BUT_RUNNABLE as UNFINISHED, and every other status as it is", () => {
    expect(getResidentProcessStatus("UNFINISHED_BUT_RUNNABLE")).toBe("UNFINISHED");
    expect(getResidentProcessStatus("IN-PROGRESS")).toBe("IN-PROGRESS");
    expect(getResidentProcessStatus(undefined)).toBeUndefined();
  });
});
