// The text of a user file as the program files panel edits it. The text areas
// of the browser and CodeMirror hold every line end as "\n", so a file keeps its
// own only when the panel puts them back.

// The line ends of a text: those of Linux, those of Windows, or both, or others,
// which an edit could not put back as they were.
export type LineEnds = "\n" | "\r\n" | "mixed";

// Takes the text of a file; returns its line ends, those of Linux for a text
// of one line.
export function findLineEnds(text: string): LineEnds {
  const returns = text.match(/\r/g)?.length ?? 0;
  if (returns === 0) {
    return "\n";
  }
  const windowsEnds = text.match(/\r\n/g)?.length ?? 0;
  const newlines = text.match(/\n/g)?.length ?? 0;
  return returns === windowsEnds && newlines === windowsEnds ? "\r\n" : "mixed";
}

// Takes the text of a file; returns it with every line end as "\n".
export function toEditedText(text: string): string {
  return text.replace(/\r\n?/g, "\n");
}

// Takes a text as it was edited and the line ends of its file; returns the text
// to write in the file.
export function toFileText(edited: string, lineEnds: LineEnds): string {
  return lineEnds === "\r\n" ? edited.replace(/\n/g, "\r\n") : edited;
}

// What was read of a file that decides whether the panel can edit it.
export interface ReadText {
  // Whether the file has more lines than were read.
  truncated: boolean;
  // Whether it has bytes that are not UTF-8, read as a replacement character.
  replaced: boolean;
  lineEnds: LineEnds;
}

// Takes what was read of a file and whether the web UI writes the file itself,
// as it does the generated script; returns the line that the panel shows above
// it, or null when there is nothing to say.
export function describeUneditableText(read: ReadText, isWrittenByWebUi: boolean): string | null {
  if (isWrittenByWebUi) {
    // No editor to suggest: every save writes the file again
    return read.truncated ? "This file is too long to show whole: only its beginning is shown." : null;
  }
  if (read.truncated) {
    return "This file is too long to edit here: only its beginning is shown. Edit it with another editor.";
  }
  if (read.replaced) {
    return "This file has characters that are not UTF-8, shown as \uFFFD. Saving it here would lose them: edit it with another editor.";
  }
  if (read.lineEnds === "mixed") {
    return "This file has line ends that the browser does not keep, such as a mix of those of Windows and Linux. Saving it here would change them: edit it with another editor.";
  }
  return null;
}
