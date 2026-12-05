import { describe, expect, it } from "vitest";

import { buildClaudeCommand, quoteShellWord } from "./claudeCommand";

describe("quoteShellWord", () => {

  it("leaves a plain path as it is", () => {
    expect(quoteShellWord("/home/me/programs/wordcount")).toBe("/home/me/programs/wordcount");
    expect(quoteShellWord("http://127.0.0.1:8000")).toBe("http://127.0.0.1:8000");
  });

  it("quotes what the shell would read otherwise, a quote of its own included", () => {
    expect(quoteShellWord("/home/me/my programs")).toBe("'/home/me/my programs'");
    expect(quoteShellWord("/tmp/$HOME;ls")).toBe("'/tmp/$HOME;ls'");
    expect(quoteShellWord("~/x")).toBe("'~/x'");
    expect(quoteShellWord("/tmp/it's")).toBe("'/tmp/it'\\''s'");
    expect(quoteShellWord("")).toBe("''");
  });

});

describe("buildClaudeCommand", () => {

  it("names the home directory and the backend", () => {
    expect(buildClaudeCommand("/home/me/my programs/wc", "http://127.0.0.1:8000")).toBe(
      "debasher_claude --home-dir '/home/me/my programs/wc' --url http://127.0.0.1:8000"
    );
  });

  it("runs through the prefix given", () => {
    expect(buildClaudeCommand("/data/wc", "http://127.0.0.1:8000", "docker compose exec -it debasher")).toBe(
      "docker compose exec -it debasher debasher_claude --home-dir /data/wc --url http://127.0.0.1:8000"
    );
  });

  it("passes Claude Code the option that continues or resumes a conversation", () => {
    expect(buildClaudeCommand("/data/wc", "http://127.0.0.1:8000", null, "new")).toBe(
      "debasher_claude --home-dir /data/wc --url http://127.0.0.1:8000"
    );
    expect(buildClaudeCommand("/data/wc", "http://127.0.0.1:8000", null, "continue")).toBe(
      "debasher_claude --home-dir /data/wc --url http://127.0.0.1:8000 -- --continue"
    );
    expect(buildClaudeCommand("/data/wc", "http://127.0.0.1:8000", "docker compose exec -it debasher", "resume")).toBe(
      "docker compose exec -it debasher debasher_claude --home-dir /data/wc --url http://127.0.0.1:8000 -- --resume"
    );
  });

});
