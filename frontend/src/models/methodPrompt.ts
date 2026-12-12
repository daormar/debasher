import type { FuncLanguage, MethodCodeKey, ProgramProcess } from "./process";
import type { Program } from "./program";
import {
  ASK_BEFORE_GUESSING,
  buildCommentSection,
  formatDescriptionItem,
  buildOptionsSection,
  joinPromptSections,
} from "./codePrompt";
import { buildCodeSection, buildProcessCodeSection } from "./optionsHandlerPrompt";
import { PYTHON_SKIP_RULES, getProcessMethod, type ProcessMethod } from "./processMethods";
import { isFuncTemplate } from "./codeTemplates";

// Takes a program, one of its processes, the key of an additional method,
// the draft, the code request and the language of the code (a skip file in
// Python for the skip method); returns the code prompt of the method, as that
// of the code of a process (see buildCodePrompt) with the rules of the method
// from PROCESS_METHODS.
export function buildMethodPrompt(
  program: Program,
  process: ProgramProcess,
  key: MethodCodeKey,
  draft: string,
  request: string,
  language: FuncLanguage = "bash",
): string {
  const method = getProcessMethod(key);
  const funcName = `${process.name}_${method.name}`;
  // Only skip may be a file in Python; every other method is Bash
  const codeLanguage: FuncLanguage = language === "python" && key === "skipCode" ? "python" : "bash";
  const texts = METHOD_LANGUAGE_TEXTS[codeLanguage];

  return joinPromptSections([
    [
      `# Write the \`${method.name}\` method of the DeBasher process \`${process.name}\``,
      "",
      `DeBasher runs programs made of processes, each of which receives its options from the engine and may define methods that the engine calls around its work. Write the \`${method.name}\` method of the process described below.`,
    ],
    ["## How the engine runs the method", "", ...texts.describeRules(method, funcName)],
    ["## The program", "", `- Name: \`${program.name}\``, ...formatDescriptionItem(program.description)],
    [
      "## The process",
      "",
      `- Name: \`${process.name}\``,
      ...formatDescriptionItem(process.description),
      ...(process.optionsHandler.mode === "standard"
        ? []
        : [`- Tasks: the process runs as several tasks (options handler mode \`${process.optionsHandler.mode}\`).`]),
    ],
    buildMethodOptionsSection(program, process, method),
    // A method acts on what the process does (the files it writes, the
    // environments it activates)
    buildProcessCodeSection(process, "what the process does"),
    buildCodeSection(texts.getCodeToComplete(draft), codeLanguage),
    [
      "## What the code has to do",
      "",
      request.trim() !== ""
        ? request.trim()
        : `Write the \`${method.name}\` method that the description and the code of the process call for.`,
    ],
    buildCommentSection(codeLanguage, [texts.commentRule]),
    ["## What to return", "", ASK_BEFORE_GUESSING, "", texts.describeAnswer(funcName)],
  ]);
}

// Takes a program, one of its processes and one of its methods; returns the
// section of the options: those that the method receives, or, for a method
// that receives none, those that the code of the process reads.
function buildMethodOptionsSection(program: Program, process: ProgramProcess, method: ProcessMethod): string[] {
  if (!method.receivesOptions) {
    return buildOptionsSection(
      program,
      process,
      "The method receives no options; the options of the process, which its code reads, show what it works on:",
    );
  }
  // The method reads them as a Bash function does (or as task.value does,
  // the same way), whatever the language of the process: the value of a
  // value descriptor, not its path
  return buildOptionsSection(program, { ...process, language: "bash" });
}

// What the code prompt of a method says that depends on the language of its
// code: the rules of the method, the code to complete, the comment at its
// start and the form of the answer.
interface MethodLanguageTexts {
  describeRules: (method: ProcessMethod, funcName: string) => string[];
  getCodeToComplete: (draft: string) => string;
  commentRule: string;
  describeAnswer: (funcName: string) => string;
}

// The texts of MethodLanguageTexts for a Bash body and for a skip file in
// Python.
const METHOD_LANGUAGE_TEXTS: Record<FuncLanguage, MethodLanguageTexts> = {
  bash: {
    describeRules: (method, funcName) => [
      `- The method is a Bash function, \`${funcName}()\`, whatever the language of the process. You write only its body: the line \`${funcName}()\` and the braces around the body are already written.`,
      ...method.rules.map(rule => `- ${rule}`),
    ],
    getCodeToComplete: draft => draft,
    commentRule: "- A comment at the start of the body: what the method does for this process, and why when it is not obvious.",
    describeAnswer: funcName => `Return the whole body of the method in a single fenced code block tagged \`bash\`, with nothing else inside the block, and without the line \`${funcName}()\` and the braces around the body.`,
  },
  python: {
    describeRules: (_method, funcName) => [
      `- The method is a Python file that defines a function \`skip(task)\`, which the Bash function \`${funcName}()\` of the module calls through the engine, whatever the language of the process.`,
      ...PYTHON_SKIP_RULES.map(rule => `- ${rule}`),
    ],
    // The first code of the editor counts as none
    getCodeToComplete: draft => (isFuncTemplate(draft) ? "" : draft),
    commentRule: "- A docstring for `skip`: when the task is skipped for this process, and why when it is not obvious.",
    describeAnswer: () => "Return the whole file in a single fenced code block tagged `python`, with nothing else inside the block: the function `skip(task)` and what it needs.",
  },
};
