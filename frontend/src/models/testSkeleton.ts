import { toOneLine } from "./codePrompt";
import { getNodeOptionRole, observesOutside, WATCH_DIR_OPTION_LABEL } from "./node";
import type { ProgramOption } from "./option";
import { stripLeadingDashes } from "./option";
import type { ProgramProcess } from "./process";
import type { Program } from "./program";

/**
 * The test skeleton that "Add test" writes for a process (see "Adding a
 * test" in doc/design_doc_webui.md): a process test, run with bats, for a
 * process of a general program, and a node test, run with pytest, for a
 * node whose node kind is FBPProcess or DirectoryWatcher. The MCP server
 * writes the same one.
 *
 * A skeleton is a starting point, not a test: each of its tests ends with
 * a line that fails on purpose, so that "Run tests" never reports a
 * skeleton as a test that passes.
 */

// The directory of the tests, inside the home directory.
export const TEST_DIR = "test";

/**
 * Returns true when "Add test" is offered on `process` of `program`: on
 * every process of a general program, and on a node whose node kind is
 * FBPProcess or DirectoryWatcher.
 */
export function offersAddTest(program: Program, process: ProgramProcess): boolean {
  // The node harness builds no other node kind
  return (
    program.programType !== "resident" ||
    process.nodeKind === "FBPProcess" ||
    process.nodeKind === "DirectoryWatcher"
  );
}


// Takes a program and one of its processes; returns the name of its test
// skeleton that "Add test" proposes: <process>.bats or test_<process>.py.
export function getDefaultTestFileName(program: Program, process: ProgramProcess): string {
  return program.programType === "resident" ? `test_${toPythonName(process.name)}.py` : `${process.name}.bats`;
}

/**
 * Takes a program and the name of a file of its test directory; returns why
 * the name cannot name a test file of the program, or null when it can.
 */
export function findTestFileNameProblem(program: Program, fileName: string): string | null {
  // Only the names that debasher_test runs: a file under another name would
  // hold a test that never runs
  if (program.programType === "resident") {
    return /^test_\w+\.py$/.test(fileName)
      ? null
      : "A node test is a file test_<name>.py, with letters, digits and underscores in <name>, which debasher_test runs with pytest.";
  }
  return /^[\w-][\w.-]*\.bats$/.test(fileName)
    ? null
    : "A process test is a file <name>.bats, with letters, digits, dots, dashes and underscores, which debasher_test runs with bats.";
}

// Takes the name of a test file; returns its path relative to the home
// directory.
export function getTestFilePath(fileName: string): string {
  return `${TEST_DIR}/${fileName}`;
}

/**
 * Takes a program and one of its processes; returns the sentence with which
 * "Add test" tells the user, before writing it, what its test skeleton is.
 */
export function describeTestSkeleton(program: Program, process: ProgramProcess): string {
  return (
    `Writes a first test for ${process.name}: ${describeSkeletonTests(program, process)}. Its tests fail on ` +
    "purpose until you fill in its TODOs, real values and checks, and remove the line that makes them fail. " +
    '"Run tests" runs it with the other tests of the program.'
  );
}

// Takes a program and one of its processes; returns, in words, the kind of
// its test skeleton and what its tests do.
function describeSkeletonTests(program: Program, process: ProgramProcess): string {
  if (program.programType !== "resident") {
    return `a process test (bats) that runs ${process.name} with placeholders for its options`;
  }
  if (process.nodeKind === "DirectoryWatcher") {
    return `a node test (pytest) that builds ${process.name} and observes a directory for it to watch`;
  }
  const observes = observesOutside(process) ? " and observes" : "";
  // A non-durable program gets neither the restart nor the replay test
  if (program.durability === "non-durable") {
    return `a node test (pytest) that builds ${process.name} and feeds it a packet${observes}`;
  }
  return `a node test (pytest) that builds ${process.name}, feeds it a packet${observes}, restarts it and checks a replay`;
}

// Takes a program and one of its processes; returns the test skeleton of
// the process: a process test in a general program, a node test in a
// resident one.
export function buildTestSkeleton(program: Program, process: ProgramProcess): string {
  return program.programType === "resident" ? buildNodeTestSkeleton(program, process) : buildProcessTestSkeleton(process);
}

// Takes the name of a process; returns it with every character that a
// Python name cannot hold turned into an underscore.
function toPythonName(name: string): string {
  // pytest imports a test file as a module, and a dot of a qualified name
  // would make its name a package path
  return name.replace(/\W/g, "_");
}

// Takes options and the indentation of a comment; returns a comment line
// for each option, with its label and its description.
function formatOptionComments(options: ProgramOption[], indent: string): string[] {
  return options.map(option => {
    const description = toOneLine(option.description);
    return `${indent}#   ${option.label}${description ? `: ${description}` : ""}`;
  });
}

// Takes the line that fails on purpose in the language of a skeleton;
// returns the lines that end every test of the skeleton: that line, under a
// TODO that says to remove it once the checks are written.
function makeFailLines(failLine: string): string[] {
  return [
    "    # TODO: once the checks above are written, remove the line below,",
    "    # which makes a skeleton fail",
    `    ${failLine}`,
  ];
}

// Takes a process of a general program; returns its process test, a bats
// file that runs the process with debasher_process.
function buildProcessTestSkeleton(process: ProgramProcess): string {
  const flags = process.options.filter(option => option.direction === "input" && option.dataType === "None");
  const given = process.options.filter(option => !flags.includes(option));

  // Each option on a line of its own, joined with backslashes: a flag is
  // never one of them, since a line commented out in the middle would end
  // the command there
  const args = given.map(option =>
    option.direction === "output"
      ? `${option.label} "\${BATS_TEST_TMPDIR}/${stripLeadingDashes(option.label)}"`
      : `${option.label} TODO`
  );
  const command = [`    run debasher_process ${process.name}`, ...args.map(arg => `        ${arg}`)].join(" \\\n");

  const lines = [
    `# Process tests of ${process.name}, run with debasher_test`,
    "",
    'load "${DEBASHER_BATS_HELPERS}"',
    "",
    `@test "${process.name} does what it should" {`,
  ];
  if (process.options.length > 0) {
    lines.push(`    # Options of ${process.name}:`, ...formatOptionComments(process.options, "    "));
  }
  if (flags.length > 0) {
    lines.push(`    # Flags, to add to the command if the test needs them: ${flags.map(flag => flag.label).join(" ")}`);
  }
  if (given.some(option => option.direction === "input")) {
    lines.push("    # TODO: replace each TODO value with the value of the test");
  }
  lines.push(
    command,
    '    [ "${status}" -eq 0 ]',
    "    # TODO: check what the process wrote",
    "",
    ...makeFailLines("false"),
    "}",
    ""
  );
  return lines.join("\n");
}

// Takes a resident program and one of its nodes; returns its node test, a
// pytest file that builds the node with load_node.
function buildNodeTestSkeleton(program: Program, process: ProgramProcess): string {
  const roleOf = (option: ProgramOption) => getNodeOptionRole(program, process, option);
  const inputs = process.options
    .filter(option => roleOf(option) === "businessInput" || roleOf(option) === "externalInput")
    .map(option => stripLeadingDashes(option.label));
  const outputs = process.options
    .filter(option => roleOf(option) === "businessOutput")
    .map(option => stripLeadingDashes(option.label));
  const configuration = process.options.filter(option => roleOf(option) === "configuration");

  const node: NodeSkeleton = {
    name: toPythonName(process.name),
    feed:
      inputs.length > 0
        ? ["    # TODO: the packet of the test", `    under_test.feed(${JSON.stringify(inputs[0])}, "TODO")`]
        : ["    # The node has no business input to feed"],
    sentCheck:
      outputs.length > 0
        ? [`    assert under_test.sent(${JSON.stringify(outputs[0])}) == ["TODO"]`]
        : ["    # The node has no business output to check"],
    fail: makeFailLines('pytest.fail("write the checks of this test")'),
  };

  // A node of a non-durable program is never restored from its state and
  // replays nothing: the harness refuses restart() and check_replay for it
  const durable = program.durability !== "non-durable";
  const tests =
    process.nodeKind === "DirectoryWatcher"
      ? makeWatcherTests(node, durable)
      : makeFbpProcessTests(node, inputs, durable, observesOutside(process));

  const lines = makeNodeTestHeader(process, inputs, outputs, configuration);
  for (const test of tests) {
    lines.push("", ...test);
  }
  lines.push("");
  return lines.join("\n");
}

// Takes a node, its input ports, its output ports and its configuration
// options; returns the head of its node test: the imports and node(), which
// builds the node with load_node.
function makeNodeTestHeader(
  process: ProgramProcess,
  inputs: string[],
  outputs: string[],
  configuration: ProgramOption[],
): string[] {
  const loadCall = `load_node(${JSON.stringify(process.name)}, opts=opts, inputs=${formatPythonList(inputs)}, outputs=${formatPythonList(outputs)})`;
  const lines = [
    `"""`,
    `Node tests of ${process.name}, run with debasher_test.`,
    `"""`,
    "",
    "import pytest",
    "",
    "from debasher_runtime_testing import load_node",
    "",
    "",
    "def node(opts=None):",
  ];
  if (configuration.length > 0) {
    lines.push("    # Configuration options that opts could give:", ...formatOptionComments(configuration, "    "));
  }
  lines.push(`    return ${loadCall}`, "");
  return lines;
}

// What the tests of a node skeleton share: the Python name of the node and
// the lines that feed it, check what it sent and fail on purpose.
interface NodeSkeleton {
  name: string;
  feed: string[];
  sentCheck: string[];
  fail: string[];
}

// Takes the shared lines of a node skeleton, its input ports, whether the
// program is durable and whether the node observes the outside world;
// returns the tests of an FBPProcess: what it sends for a packet, and, when
// durable, that it goes on after a restart and, with an input, that a
// replay gives the same; and, when it observes, what it brings in.
function makeFbpProcessTests(node: NodeSkeleton, inputs: string[], durable: boolean, observes: boolean): string[][] {
  const tests = [makeSendTest(node)];
  if (durable) {
    tests.push(makeRestartTest(node));
  }
  if (durable && inputs.length > 0) {
    tests.push(makeReplayTest(node, inputs[0]));
  }
  if (observes) {
    tests.push(makeObserveTest(node));
  }
  return tests;
}

// Takes the shared lines of a node skeleton; returns the lines of the test
// of what the node sends for a packet.
function makeSendTest(node: NodeSkeleton): string[] {
  return [
    `def test_${node.name}_sends_what_it_should():`,
    "    under_test = node()",
    ...node.feed,
    "    # TODO: what the node sent for it",
    ...node.sentCheck,
    ...node.fail,
  ];
}

// Takes the shared lines of a node skeleton; returns the lines of the test
// of a restart: the node restarted from its node state goes on.
function makeRestartTest(node: NodeSkeleton): string[] {
  return [
    `def test_${node.name}_goes_on_after_a_restart():`,
    "    under_test = node()",
    ...node.feed,
    "    under_test = under_test.restart()",
    ...node.feed,
    "    # TODO: what the restarted node sent, from the node state it got back",
    ...node.sentCheck,
    ...node.fail,
  ];
}

// Takes the shared lines of a node skeleton and the port to feed; returns the
// lines of the test of a replay, with check_replay.
function makeReplayTest(node: NodeSkeleton, input: string): string[] {
  // check_replay feeds the same messages to a node and to one restarted
  // partway, and fails unless both send the same and end in the same node
  // state
  return [
    `def test_${node.name}_gives_the_same_after_a_replay():`,
    "    # TODO: the messages that the node receives, in order",
    `    feeds = [(${JSON.stringify(input)}, "TODO"), (${JSON.stringify(input)}, "TODO")]`,
    "    node().check_replay(feeds, capture_after=1)",
    ...node.fail,
  ];
}

// Takes the shared lines of a node skeleton; returns the lines of the test
// of what an FBPProcess that observes the outside world brings in: what
// observe() injects, and what process_data then sends.
function makeObserveTest(node: NodeSkeleton): string[] {
  return [
    `def test_${node.name}_brings_in_what_it_observes():`,
    "    under_test = node()",
    "    # TODO: make the outside world show the node something to observe",
    "    injected = under_test.observe()",
    "    # TODO: what observe() brought in, and what the node sent for it",
    '    assert injected == ["TODO"]',
    ...node.sentCheck,
    ...node.fail,
  ];
}

// Takes the shared lines of a node skeleton and whether the program is
// durable; returns the tests of a DirectoryWatcher: what it brings in when a
// file arrives in its directory, and, when durable, that after a restart it
// requests no file twice.
function makeWatcherTests(node: NodeSkeleton, durable: boolean): string[][] {
  // The class has no input to feed, and needs the directory to watch: the
  // test gives it tmp_path
  const build = `    under_test = node(opts={${JSON.stringify(stripLeadingDashes(WATCH_DIR_OPTION_LABEL))}: str(tmp_path)})`;
  const files = ["    # TODO: write in tmp_path the files that the test needs", '    (tmp_path / "TODO").write_text("TODO")'];
  const tests = [
    [
      `def test_${node.name}_brings_in_what_it_observes(tmp_path):`,
      build,
      ...files,
      "    # A file is complete once it stayed the same for STABLE_OBSERVATIONS",
      "    # observations in a row (two by default)",
      "    under_test.observe()",
      "    injected = under_test.observe()",
      "    # TODO: what observe() brought in, and what the node sent for it",
      '    assert injected == ["TODO"]',
      ...node.sentCheck,
      ...node.fail,
    ],
    [
      `def test_${node.name}_requests_nothing_twice_after_a_restart(tmp_path):`,
      build,
      ...files,
      "    under_test.observe()",
      "    under_test.observe()",
      "    under_test = under_test.restart()",
      "    under_test.observe()",
      "    under_test.observe()",
      "    # TODO: after a restart observe() brings the files in again, and",
      "    # process_data drops them: check what the node sent",
      ...node.sentCheck,
      ...node.fail,
    ],
  ];
  // The restart test needs the node state, which a non-durable program
  // never restores
  return durable ? tests : tests.slice(0, 1);
}

// Takes names; returns them as a Python list of strings.
function formatPythonList(names: string[]): string {
  return `[${names.map(name => JSON.stringify(name)).join(", ")}]`;
}
