// DEBASHER_MOD_DIR, the directories where the engine looks for the modules
// that a program loads. The program keeps it the way the engine reads it, a
// single string with the directories separated by MOD_DIR_SEP; the editor
// shows it one directory per line, which is easier to read and to edit when
// the paths are long.

// Matches engine/debasher_lib.sh's DEBASHER_MOD_DIR_SEP.
export const MOD_DIR_SEP = ":";

// Takes a DEBASHER_MOD_DIR value, or the text of its editor; returns its
// directories, separated by MOD_DIR_SEP, by line breaks or by both, trimmed
// and without empty entries, for which the engine would look for modules in
// the root directory.
export function splitModDir(value: string): string[] {
  return value
    .split(/[:\n]/)
    .map(entry => entry.trim())
    .filter(Boolean);
}

// Takes the text of the editor, with a directory on each line; returns the
// value kept in the program.
export function modDirFromLines(text: string): string {
  return splitModDir(text).join(MOD_DIR_SEP);
}

// Takes the value kept in the program; returns the text that the editor shows,
// with a directory on each line.
export function modDirToLines(value: string): string {
  return splitModDir(value).join("\n");
}
