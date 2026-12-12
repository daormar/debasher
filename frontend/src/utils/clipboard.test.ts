import { afterEach, describe, expect, it, vi } from "vitest";

import { copyOrSelect } from "./clipboard";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("copyOrSelect", () => {
  it("selects the text for the keyboard when the browser refuses the write", async () => {
    vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText: vi.fn().mockRejectedValue(new Error("denied")) } });
    const textArea = document.createElement("textarea");
    textArea.value = "the prompt";
    document.body.appendChild(textArea);

    expect(await copyOrSelect("the prompt", textArea)).toBe(false);
    expect(document.activeElement).toBe(textArea);
    expect([textArea.selectionStart, textArea.selectionEnd]).toEqual([0, "the prompt".length]);
    textArea.remove();
  });
});
