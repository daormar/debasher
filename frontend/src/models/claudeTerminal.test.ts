import { describe, expect, it } from "vitest";

import {
  CLOSE_BAD_TICKET,
  CLOSE_NORMAL,
  CLOSE_TAKEN_OVER,
  composeCloseQuestion,
  describeEnding,
  describePhase,
  readExitStatus,
  describeRefusal,
  buildResizeMessage,
} from "./claudeTerminal";

describe("claudeTerminal", () => {

  it("reads the exit status of the control message of the backend, and nothing else", () => {
    expect(readExitStatus('{"exit": 0}')).toBe(0);
    expect(readExitStatus('{"exit": -9}')).toBe(-9);
    expect(readExitStatus('{"exit": "0"}')).toBeNull();
    expect(readExitStatus('{"other": 1}')).toBeNull();
    expect(readExitStatus("null")).toBeNull();
    expect(readExitStatus("not json")).toBeNull();
  });

  it("gives the size of the terminal as the backend reads it", () => {
    expect(JSON.parse(buildResizeMessage(120, 30))).toEqual({ resize: [120, 30] });
  });

  it("says why a session ended", () => {
    expect(describeEnding(CLOSE_NORMAL, 0)).toBe("Claude Code ended.");
    expect(describeEnding(CLOSE_NORMAL, 3)).toBe("Claude Code ended with exit status 3.");
    expect(describeEnding(CLOSE_NORMAL, -9)).toBe("Claude Code ended, killed by signal 9.");
    expect(describeEnding(CLOSE_TAKEN_OVER, null)).toBe("The session was opened in another page.");
    expect(describeEnding(CLOSE_BAD_TICKET, null)).toMatch(/could not open/);
    expect(describeEnding(1006, null)).toMatch(/connection to the backend was lost/);
    expect(describeEnding(CLOSE_NORMAL, null)).toMatch(/connection to the backend was lost/);
  });

  it("says how the session goes, and the notice of how it ended", () => {
    expect(describePhase("starting", null)).toBe("Starting...");
    expect(describePhase("running", null)).toBe("Running");
    expect(describePhase("ended", "Claude Code ended.")).toBe("Claude Code ended.");
  });

  it("says why a session could not start", () => {
    expect(describeRefusal(404, "No program is saved in '/p'")).toMatch(/save this one first/);
    expect(describeRefusal(409, "")).toBe("Claude Code is already open on this program in another page.");
    expect(describeRefusal(503, "debasher_claude is not installed with this backend"))
      .toBe("debasher_claude is not installed with this backend.");
    expect(describeRefusal(503, "")).toBe("Claude Code cannot run in the page here.");
    expect(describeRefusal(500, "boom")).toBe("The session could not start (500): boom.");
  });

  it("asks before closing only what would be lost", () => {
    expect(composeCloseQuestion(false, false)).toBeNull();
    expect(composeCloseQuestion(true, false)).toMatch(/changes made since it was last saved are lost\.$/);
    expect(composeCloseQuestion(false, true)).toBe("Close the program? The session of Claude Code ends.");
    expect(composeCloseQuestion(true, true)).toMatch(/are lost, and the session of Claude Code ends\.$/);
  });

});
