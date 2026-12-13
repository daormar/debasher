// @vitest-environment node
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

import { CLAUDE_SKILLS } from "../../src/models/claudeCommand";

// The plugin of DeBasher as it is installed: its name, the prefix of the
// commands of its skills, and a SKILL.md per skill. The modes of the launcher
// are tested with the launcher (debasherClaude.test.ts).
const PLUGIN = fileURLToPath(new URL("../../claude/plugin", import.meta.url));

// Takes the text of a SKILL.md; returns the fields of its header.
function readHeader(text: string): { name?: string; hasDescription: boolean } {
  const header = /^---\n([\s\S]*?)\n---\n/.exec(text)?.[1] ?? "";
  return { name: /^name: (.+)$/m.exec(header)?.[1].trim(), hasDescription: /^description:/m.test(header) };
}

const pluginName: string = JSON.parse(readFileSync(join(PLUGIN, ".claude-plugin", "plugin.json"), "utf8")).name;
const skills = readdirSync(join(PLUGIN, "skills"));

describe("the plugin of DeBasher", () => {

  it("names each skill in its header as its directory, with a description", () => {
    expect(skills.length).toBeGreaterThan(0);
    for (const skill of skills) {
      const header = readHeader(readFileSync(join(PLUGIN, "skills", skill, "SKILL.md"), "utf8"));
      expect(header.name, skill).toBe(skill);
      expect(header.hasDescription, skill).toBe(true);
    }
  });

  it("offers in the dialog the command of every skill, and of nothing else", () => {
    expect(CLAUDE_SKILLS.map(skill => skill.command).sort())
      .toEqual(skills.map(skill => `/${pluginName}:${skill}`).sort());
  });

  it("holds every file that a skill reads", () => {
    for (const skill of skills) {
      const text = readFileSync(join(PLUGIN, "skills", skill, "SKILL.md"), "utf8");
      const paths = [...text.matchAll(/\$\{CLAUDE_PLUGIN_ROOT\}\/([^\s`'")]+)/g)].map(match => match[1]);
      for (const path of paths) {
        expect(existsSync(join(PLUGIN, path)), `${skill}: ${path}`).toBe(true);
      }
    }
  });

});
