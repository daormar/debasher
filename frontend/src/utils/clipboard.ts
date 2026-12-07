// Takes a text and the text area that shows it; copies the text to the
// clipboard and returns true, or, when the browser has no clipboard or
// refuses it, selects the text area for the keyboard to copy and returns
// false.
export async function copyOrSelect(
  text: string,
  textArea: HTMLTextAreaElement | null,
): Promise<boolean> {
  try {
    // A page served over plain HTTP from another machine has no clipboard
    if (!navigator.clipboard) {
      throw new Error("no clipboard");
    }
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    textArea?.focus();
    textArea?.select();
    return false;
  }
}
