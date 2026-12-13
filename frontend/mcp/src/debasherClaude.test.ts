// @vitest-environment node
import { execFileSync, spawnSync } from "node:child_process";
import {
  chmodSync, existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, realpathSync, rmSync, symlinkSync, writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { afterAll, beforeAll, describe, expect, it } from "vitest";

import { SERVER_NAME } from "./claudeSettings";

// debasher_claude as `make` builds it (see frontend/Makefile.am), with a
// debasher_mcp that answers --claude-settings and a Claude Code that writes
// down the directory it starts in and the arguments it is given.
const SOURCE = fileURLToPath(new URL("../../claude/debasher_claude.sh", import.meta.url));

let root = "";
let launcher = "";
let fakeClaude = "";
let home = "";

const SETTINGS = '{"permissions":{"allow":["mcp__debasher__get_program"],"ask":[],"deny":[]}}';

function executable(path: string, text: string) {
  writeFileSync(path, text);
  chmodSync(path, 0o755);
}

beforeAll(() => {
  root = realpathSync(mkdtempSync(join(tmpdir(), "debasher-claude-")));
  const bin = join(root, "bin");
  mkdirSync(bin);
  mkdirSync(join(root, "share", "claude", "plugin"), { recursive: true });
  const bash = execFileSync("bash", ["-c", "command -v bash"]).toString().trim();
  launcher = join(bin, "debasher_claude");
  executable(launcher,
    `#! ${bash}\ndebasher_pkgdatadir="${root}/share"\ndebasher_bindir="${bin}"\n${readFileSync(SOURCE, "utf8")}`);
  executable(join(bin, "debasher_mcp"),
    `#!/bin/sh\n[ "$1" = "--claude-settings" ] && echo '${SETTINGS}'\n`);
  fakeClaude = join(root, "claude");
  executable(fakeClaude,
    `#!/bin/sh\npwd > "${root}/claude.cwd"\nfor arg in "$@"; do printf '%s\\n----\\n' "$arg"; done > "${root}/claude.args"\n`);
  home = join(root, "home with space");
  mkdirSync(home, { recursive: true });
  writeFileSync(join(home, "program.yaml"), "schema_version: 1\nname: p\n");
});

afterAll(() => {
  execFileSync("rm", ["-rf", root]);
});

function launch(args: string[]) {
  return spawnSync(launcher, args, { env: { ...process.env, DEBASHER_CLAUDE_CMD: fakeClaude }, encoding: "utf8" });
}

function claudeArgs(): string[] {
  return readFileSync(join(root, "claude.args"), "utf8").split("\n----\n").slice(0, -1);
}

function option(args: string[], name: string): string {
  return args[args.indexOf(name) + 1];
}

describe("debasher_claude", () => {

  it("starts Claude Code in the home directory with the server, its permissions and the plugin of DeBasher", () => {
    const result = launch(["--home-dir", home, "--url", "http://127.0.0.1:8123"]);

    expect(result.status).toBe(0);
    expect(readFileSync(join(root, "claude.cwd"), "utf8").trim()).toBe(home);
    const args = claudeArgs();
    expect(option(args, "--plugin-dir")).toBe(join(root, "share", "claude", "plugin"));
    // The skills read the reference of the plugin without asking, and only read it.
    expect(option(args, "--allowedTools")).toBe(`Read(/${join(root, "share", "claude", "plugin")}/**)`);
    expect(args).not.toContain("--add-dir");
    // Under the name that the permissions give its tools.
    expect(JSON.parse(option(args, "--mcp-config"))).toEqual({
      mcpServers: { [SERVER_NAME]: { command: join(root, "bin", "debasher_mcp"), args: ["--url", "http://127.0.0.1:8123"] } },
    });
    expect(option(args, "--settings")).toBe(SETTINGS);
    expect(option(args, "--append-system-prompt")).toContain(`home directory is ${home}`);
    // It may run in the editor, which a reload of its tab would end.
    expect(option(args, "--append-system-prompt")).toContain("ends a session that runs in the editor");
    expect(args.some(arg => arg.startsWith("/debasher:"))).toBe(false);
  });

  it("starts the session with the skill of the mode given, and passes on what follows --", () => {
    const result = launch(["--home-dir", home, "--mode", "design", "--", "--model", "opus"]);

    expect(result.status).toBe(0);
    expect(claudeArgs().slice(-4)).toEqual(["--model", "opus", "--", "/debasher:design"]);
  });

  it("gives the prompt to the skill of the mode, as a single first message after every option", () => {
    launch(["--home-dir", home, "--mode", "implement", "--prompt", "fill in count", "--", "--allowedTools", "Read"]);
    expect(claudeArgs().slice(-4)).toEqual(["--allowedTools", "Read", "--", "/debasher:implement fill in count"]);

    launch(["--home-dir", home, "--mode", "review", "--prompt", "count_words"]);
    expect(claudeArgs().at(-1)).toBe("/debasher:review count_words");

    launch(["--home-dir", home, "--prompt", "what is a FIFO?"]);
    expect(claudeArgs().at(-1)).toBe("what is a FIFO?");
  });

  it("gives the session the theme given, besides the permissions, and no theme without one", () => {
    expect(launch(["--home-dir", home, "--theme", "light"]).status).toBe(0);
    expect(JSON.parse(option(claudeArgs(), "--settings"))).toEqual({ theme: "light", ...JSON.parse(SETTINGS) });

    expect(launch(["--home-dir", home]).status).toBe(0);
    expect(JSON.parse(option(claudeArgs(), "--settings"))).not.toHaveProperty("theme");
  });

  it("talks to the backend at the default URL of the web UI when none is given", () => {
    launch(["--home-dir", home]);

    expect(JSON.parse(option(claudeArgs(), "--mcp-config")).mcpServers.debasher.args).toEqual(["--url", "http://127.0.0.1:8000"]);
  });

  it("prints the command instead of running it with --dry-run", () => {
    const result = launch(["--home-dir", home, "--mode", "help", "--dry-run"]);

    expect(result.status).toBe(0);
    expect(result.stdout).toMatch(/^cd .*home\\ with\\ space && /);
    expect(result.stdout).toContain("/debasher:help");
  });

  // Claude Code compares the paths it reads without symbolic links, so the
  // rule on Read names the real path of the plugin
  it("gives the plugin by its real path when the package data lies behind a symbolic link", () => {
    const linked = join(root, "bin", "debasher_claude_linked");
    symlinkSync(join(root, "share"), join(root, "linked_share"));
    const source = readFileSync(launcher, "utf8").replace(`debasher_pkgdatadir="${root}/share"`, `debasher_pkgdatadir="${root}/linked_share"`);
    executable(linked, source);

    const result = spawnSync(linked, ["--home-dir", home], {
      env: { ...process.env, DEBASHER_CLAUDE_CMD: fakeClaude }, encoding: "utf8",
    });

    expect(result.status).toBe(0);
    const args = claudeArgs();
    expect(option(args, "--plugin-dir")).toBe(join(root, "share", "claude", "plugin"));
    expect(option(args, "--allowedTools")).toBe(`Read(/${join(root, "share", "claude", "plugin")}/**)`);
  });

  // The modes are the names of the skills of the plugin
  it("starts a session in the mode of each skill of the plugin", () => {
    const skills = readdirSync(fileURLToPath(new URL("../../claude/plugin/skills", import.meta.url)));
    expect(skills.length).toBeGreaterThan(0);
    for (const skill of skills) {
      const result = launch(["--home-dir", home, "--mode", skill, "--dry-run"]);
      expect(result.status, skill).toBe(0);
      expect(result.stdout).toContain(`/debasher:${skill}`);
    }
  });

  it("refuses to start without the plugin of DeBasher", () => {
    execFileSync("mv", [join(root, "share", "claude", "plugin"), join(root, "share", "claude", "moved")]);
    try {
      const result = launch(["--home-dir", home]);
      expect(result.status).toBe(1);
      expect(result.stderr).toMatch(/plugin of DeBasher is missing/);
    } finally {
      execFileSync("mv", [join(root, "share", "claude", "moved"), join(root, "share", "claude", "plugin")]);
    }
  });

  // JSON takes no control character in a string as it is, and Claude Code
  // would refuse the MCP configuration or the settings
  it("refuses a URL or a theme with a control character, before starting Claude Code", () => {
    rmSync(join(root, "claude.args"), { force: true });

    const url = launch(["--home-dir", home, "--url", "http://127.0.0.1:8000/\nx"]);
    expect(url.status).toBe(1);
    expect(url.stderr).toMatch(/the URL holds a control character/);
    const theme = launch(["--home-dir", home, "--theme", "light\tdark"]);
    expect(theme.status).toBe(1);
    expect(theme.stderr).toMatch(/the theme holds a control character/);
    expect(existsSync(join(root, "claude.args"))).toBe(false);
  });

  it("refuses a directory with no program saved, an unknown mode and a missing home directory", () => {
    const empty = join(root, "empty");
    mkdirSync(empty, { recursive: true });

    expect(launch(["--home-dir", empty]).stderr).toMatch(/no program is saved/);
    expect(launch(["--home-dir", home, "--mode", "everything"]).stderr).toMatch(/unknown mode/);
    expect(launch([]).stderr).toMatch(/--home-dir option should be given/);
    expect(launch(["--home-dir", home, "--bogus"]).status).toBe(1);
  });

});
