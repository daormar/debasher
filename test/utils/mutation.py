#!/usr/bin/env python3
"""Mutation report: the faults that the tests would not notice.

Puts one fault at a time in a copy of the code (a mutant), runs the tests
that reach it, and reports the mutants that no test fails on: the survivors.
The terms, the operators and how to read the report are in the section
"Mutation" of test/utils/README.md.

Usage: mutation.py [--point] [--since COMMIT] [--max-tier TIER] [--jobs N]
           [--real-tests FILE] [--real-filter EXPR] [--json FILE]
           [--no-sandbox] [PATH ...]

PATH is a source file of engine/ (.sh or .py) or api/ (.py), or one of the
two directories, which take long: about an hour for both. Without PATH, the
files that changed since COMMIT, `HEAD` (what is not committed yet) unless
--since says another.

Without --point it makes function mutants, which empty the body of a
function; with it, point mutants, which change one condition, call or exit.
With --since, or without PATH, only the functions, or the lines, that
changed are mutated.

The tests are run by tiers, from cheap to expensive, up to --max-tier, and
only what survives a tier goes to the next one:

- fast (default): in Python, the tests that execute the mutated lines, of
  every file not listed in SLOW_TEST_FILES; in Bash, the bats file of the
  source file and those that name the function;
- slow: in Python, the same of the files listed there; in Bash, every other
  bats file;
- real: runs of the installed debasher_exec (--real-tests, a pytest file,
  and --real-filter, its -k expression). It is for the code of the engine,
  and needs `make install` under the top of the project.

It needs pytest and coverage (api/requirements-dev.txt), bats and a built
engine (`make`). Nothing is written in the project: each job works on a
copy of it under the temporary directory, and the tests run in a sandbox
(see mutation_sandbox.py), without which the script refuses to start unless
--no-sandbox is given.
"""

import argparse
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

try:
    import coverage
except ImportError:
    sys.exit("mutation.py: module coverage not found: install "
             "api/requirements-dev.txt into the Python that runs this script")

from mutants import make_mutants
from mutation_sandbox import EXIT_NO_SANDBOX, EXIT_TIMEOUT, can_restrict

UTILS = Path(__file__).resolve().parent
ROOT = UTILS.parents[1]
SOURCE_DIRS = ("api", "engine")
TIERS = ("fast", "slow", "real")

# What a copy of the project needs: the sources, the build and the
# installation. The virtual environment is linked, not copied.
COPIED_DIRS = ("api", "bin", "data", "engine", "frontend", "lib", "libexec",
               "rtdocs/source", "sdk", "share", "test")
INSTALLED_DIRS = ("bin", "lib", "libexec")
IGNORED_IN_COPY = shutil.ignore_patterns(
    "__pycache__", ".pytest_cache", ".venv", "node_modules", ".git")

# The files that take more than a few seconds, most of them because they
# run the tools of the engine for every example program
SLOW_TEST_FILES = {
    "test/api/test_execution.py",
    "test/api/test_program_import.py",
    "test/api/test_resident_generation.py",
    "test/api/test_resident_import.py",
    "test/api/test_round_trip.py",
}
# The bats files of a source file that are not named after it
BATS_FILES = {
    "debasher_builtin_sched_lib.sh": "builtin_sched_lib.bats",
    "debasher_lib_sched_builtin.sh": "lib_sched.bats",
    "debasher_lib_sched_procs.sh": "lib_sched.bats",
    "debasher_lib_sched_topo_sort.sh": "lib_sched.bats",
}
DEFAULT_REAL_TESTS = "test/engine/test_exec_run.py"
# Nothing of a mutant may reach a cluster, which lies out of the sandbox
NO_SLURM = "not slurm"

KILLED, TIMEOUT, SURVIVED = "killed", "timeout", "survived"
UNCOVERED, UNTRIED = "uncovered", "untried"
MIN_TIMEOUT = 30
PROGRESS_STEP = 50


class ReportError(Exception):
    """What keeps the report from being made, as the user has to read it."""


# --- Source files and changes ------------------------------------------------


def is_source_path(path):
    """Takes a path relative to the top; returns True when its file is one
    that can be mutated."""
    parts = Path(path).parts
    if not parts or parts[0] not in SOURCE_DIRS:
        return False
    if any(part.startswith(".") or part == "__pycache__" for part in parts):
        return False
    suffixes = {"api": {".py"}, "engine": {".py", ".sh"}}
    return Path(path).suffix in suffixes[parts[0]]


def list_source_paths(arguments):
    """Takes the paths given by the user; returns those of the source files
    they stand for, relative to the top and sorted. Raises ReportError for
    one that stands for none."""
    found = set()
    for argument in arguments:
        path = Path(argument).resolve()
        files = [path] if path.is_file() else path.rglob("*")
        relative = {os.path.relpath(file, ROOT) for file in files}
        sources = {file for file in relative if is_source_path(file)}
        if not sources:
            raise ReportError(f"{argument} is not, and does not hold, a "
                              "source file of engine/ or api/")
        found |= sources
    return sorted(found)


def run_git(*arguments):
    """Takes the arguments of a git command that only reads; returns its
    output. Raises ReportError when it fails."""
    result = subprocess.run(["git", *arguments], cwd=ROOT,
                            capture_output=True, text=True)
    if result.returncode != 0:
        raise ReportError(f"git {arguments[0]}: {result.stderr.strip()}")
    return result.stdout


def get_changed_lines(commit):
    """Takes a commit; returns the lines of the source files that the
    working tree has changed since it, as a dict from path to a set of line
    numbers. All the lines of a file not tracked yet count."""
    changed = {}
    path = None
    diff = run_git("diff", "-U0", "--no-color", "--no-ext-diff",
                   "--no-prefix", "--relative", commit, "--", *SOURCE_DIRS)
    for line in diff.splitlines():
        hunk = re.match(r"@@ -\S+ \+(\d+)(?:,(\d+))? @@", line)
        if line.startswith("+++ "):
            path = line[4:]
        elif hunk:
            start, count = int(hunk.group(1)), int(hunk.group(2) or 1)
            # Where lines were only removed, the two around the place
            lines = range(start, start + count) if count else (start, start + 1)
            changed.setdefault(path, set()).update(lines)
    untracked = run_git("ls-files", "--others", "--exclude-standard", "--",
                        *SOURCE_DIRS)
    for path in filter(is_source_path, untracked.splitlines()):
        count = len((ROOT / path).read_text().splitlines())
        changed[path] = set(range(1, count + 1))
    return {path: lines for path, lines in changed.items()
            if is_source_path(path)}


def collect_mutants(source, kind, changed_lines):
    """Takes a source file, the kind of its mutants and the lines of the
    file that changed (None for no limit); returns the mutants."""
    mutants = []
    for mutant in make_mutants(source.path, source.text, kind):
        first, last = mutant.lines
        if changed_lines is None or any(line in changed_lines
                                        for line in range(first, last + 1)):
            mutants.append(mutant)
    return mutants


# --- Copies of the project ---------------------------------------------------


def relocate_copy(copy):
    """Takes a copy of the project; makes the built and installed files that
    name the top of the project name the copy instead. Returns nothing."""
    pattern = re.compile(re.escape(str(ROOT)).encode() + rb"(?![\w.-])")
    for directory in (*INSTALLED_DIRS, "engine"):
        for path in (copy / directory).rglob("*"):
            if path.is_symlink() or not path.is_file():
                continue
            data = path.read_bytes()
            # A function as replacement: in a string, \ would be an escape
            relocated = pattern.sub(lambda _: str(copy).encode(), data)
            if relocated != data:
                path.write_bytes(relocated)


def make_copy(copy):
    """Takes the path of a copy of the project; makes it. Returns
    nothing."""
    for directory in COPIED_DIRS:
        if (ROOT / directory).is_dir():
            shutil.copytree(ROOT / directory, copy / directory, symlinks=True,
                            ignore=IGNORED_IN_COPY)
    if (ROOT / ".venv").exists():
        (copy / ".venv").symlink_to(ROOT / ".venv")
    (copy / "tmp").mkdir()
    relocate_copy(copy)


class SourceFile:
    """A source file as it was when the report started, which is what the
    copies get back after each mutant, whatever is edited meanwhile."""

    def __init__(self, path):
        self.path = path
        self.text = (ROOT / path).read_text()
        self.name = Path(path).name
        # The script that `make` builds from it, a preamble followed by the
        # source, and that preamble
        self.built_name = None
        self.preamble = ""

    def read_build(self):
        """Reads the preamble of the script built from the file, if it has
        one. Returns nothing. Raises ReportError when the script is missing
        or out of date."""
        built = (ROOT / self.path).with_suffix("")
        if not self.path.startswith("engine/") or not built.is_file():
            if self.name.endswith(".sh"):
                raise ReportError(f"{self.path} is not built: run make")
            return
        built_text = built.read_text()
        if not built_text.endswith(self.text):
            raise ReportError(f"engine/{built.name} is out of date: run make")
        self.built_name = built.name
        self.preamble = built_text.removesuffix(self.text)

    def write(self, copy, text):
        """Takes a copy of the project and the text of the file, mutated or
        not; writes it there, in the source file, in the script built from
        it and wherever either is installed. Returns nothing."""
        (copy / self.path).write_text(text)
        if not self.path.startswith("engine/"):
            return
        files = [copy / "engine" / self.built_name] if self.built_name else []
        for directory in INSTALLED_DIRS:
            files += [file for file in (copy / directory).rglob("*")
                      if file.name in (self.name, self.built_name)
                      and file.is_file()]
        preamble = self.preamble.replace(str(ROOT), str(copy))
        for file in files:
            is_built = file.name == self.built_name
            file.write_text(preamble + text if is_built else text)


# --- Running the tests -------------------------------------------------------


class Runner:
    """Runs commands in the sandbox of a copy of the project."""

    def __init__(self, sandboxed):
        self.sandboxed = sandboxed
        self.running = set()
        self.stopped = False

    def stop(self):
        """Ends the commands that are running, and lets no other start.
        Returns nothing."""
        self.stopped = True
        for process in list(self.running):
            process.terminate()

    def run(self, copy, command, timeout, stop_at=None, env=None):
        """Takes a copy, the command to run at its top, its time limit, the
        prefix of a line of output that stops it and what to add to the
        environment; returns its exit status and its output. Raises
        ReportError when the sandbox cannot be set up, or after stop."""
        sandbox = [sys.executable, str(UTILS / "mutation_sandbox.py"),
                   "--timeout", str(timeout)]
        if not self.sandboxed:
            sandbox.append("--no-landlock")
        if stop_at:
            sandbox += ["--stop-at", stop_at]
        full_env = os.environ | {
            "ENGINE_BUILDDIR": str(copy / "engine"),
            "PYTHONDONTWRITEBYTECODE": "1",
            "SLURM_CONF": "/dev/null",
            "TMPDIR": str(copy / "tmp"),
        } | (env or {})
        process = subprocess.Popen(
            [*sandbox, str(copy), "--", *command], cwd=copy, env=full_env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            errors="replace")
        self.running.add(process)
        # After the process is in the set, so that stop misses none
        if self.stopped:
            process.terminate()
        try:
            output, _ = process.communicate()
        except BaseException:
            process.terminate()
            process.wait()
            raise
        finally:
            self.running.discard(process)
        if self.stopped:
            raise ReportError("interrupted")
        if process.returncode == EXIT_NO_SANDBOX:
            raise ReportError(output)
        return process.returncode, output


def get_failed_test(output):
    """Takes the output of pytest or of bats; returns the name of the first
    test that failed, "" when it names none."""
    for line in output.splitlines():
        match = re.match(r"(?:FAILED|ERROR) (.+?)(?: - .*)?$|not ok \d+ (.+)",
                         line)
        if match:
            return match.group(1) or match.group(2)
    return ""


class PytestSuite:
    """The tests of a tier that a Python file is checked with: those that
    execute the lines of a mutant, which a first run measures."""

    def __init__(self, part, tier):
        self.part = part  # "api" or "engine"
        self.name = f"pytest test/{part}, {tier}"
        files = [f"test/{part}/{file.name}"
                 for file in (ROOT / "test" / part).glob("test_*.py")]
        self.files = sorted(file for file in files
                            if (file in SLOW_TEST_FILES) == (tier == "slow"))
        self.tests_by_line = {}  # (path, line) -> set of test ids
        self.seconds = 0

    def check(self, runner, copy):
        """Takes the runner and a copy that holds the code as it is; runs
        the tests there, measuring the lines that each one executes.
        Returns nothing. Raises ReportError when a test fails."""
        if not self.files:
            return
        data_dir = copy / "coverage"
        shutil.rmtree(data_dir, ignore_errors=True)
        data_dir.mkdir()
        env = write_coverage_files(data_dir, copy / self.part)
        command = [sys.executable, "-m", "coverage", "run",
                   f"--rcfile={data_dir / 'coveragerc'}", "-m", "pytest", "-q",
                   "-p", "mutation_pytest_plugin", "-p", "no:cacheprovider",
                   *self.files]
        start = time.monotonic()
        status, output = runner.run(copy, command, 3600, env=env)
        self.seconds = time.monotonic() - start
        if status != 0:
            raise ReportError(f"{self.name}: the tests fail on the code as "
                              f"it is:\n{output}")
        self.read_coverage(data_dir, copy)

    def read_coverage(self, data_dir, copy):
        """Takes the directory of the coverage data and the copy it was
        measured on; fills tests_by_line. Returns nothing."""
        for file in data_dir.glob("data*"):
            data = coverage.CoverageData(str(file))
            data.read()
            for measured in data.measured_files():
                path = os.path.relpath(measured, copy)
                contexts_by_line = data.contexts_by_lineno(measured)
                for line, contexts in contexts_by_line.items():
                    # The empty one is what runs when no test does
                    tests = {context for context in contexts if context}
                    known = self.tests_by_line.setdefault((path, line), set())
                    known |= tests

    def select_tests(self, mutant):
        """Takes a mutant; returns the ids of the tests that execute its
        lines."""
        first, last = mutant.lines
        tests = set()
        for line in range(first, last + 1):
            tests |= self.tests_by_line.get((mutant.path, line), set())
        return sorted(tests)

    def run_tests(self, runner, copy, tests):
        """Takes the runner, a copy and the tests; returns the exit status,
        0 when all pass, and the output."""
        command = [sys.executable, "-m", "pytest", "-q", "-x", "-p",
                   "no:cacheprovider", *tests]
        return runner.run(copy, command, MIN_TIMEOUT + 2 * self.seconds)


def write_coverage_files(data_dir, source_dir):
    """Takes the directory of the coverage data and that of the code to
    measure, in a copy; writes there the configuration of coverage, and a
    sitecustomize.py by which the Python processes that a test starts are
    measured too, labelled with that test. Returns what to add to the
    environment."""
    rcfile = data_dir / "coveragerc"
    rcfile.write_text(f"[run]\nsource = {source_dir}\n"
                      f"data_file = {data_dir / 'data'}\n"
                      "parallel = true\ncontext = ${MUTATION_TEST-}\n")
    (data_dir / "sitecustomize.py").write_text(
        "try:\n    import coverage\n    coverage.process_startup()\n"
        "except ImportError:\n    pass\n")
    python_path = [str(data_dir), str(UTILS), os.environ.get("PYTHONPATH", "")]
    return {
        "COVERAGE_PROCESS_START": str(rcfile),
        # The only tracer that can switch labels
        "COVERAGE_CORE": "ctrace",
        "PYTHONPATH": os.pathsep.join(filter(None, python_path)),
    }


class BatsSuite:
    """The bats files of a tier that a Bash file is checked with. Nothing
    measures the lines they execute, so they are chosen by name."""

    def __init__(self, tier):
        self.tier = tier
        self.name = f"bats, {tier}"
        self.texts = {f"test/engine/{file.name}": file.read_text()
                      for file in (ROOT / "test" / "engine").glob("*.bats")}
        self.needed = set()  # the files that some mutant is checked with
        self.seconds = {}

    def list_near_files(self, mutant):
        """Takes a mutant; returns the bats files named after its source
        file or that name its function."""
        source = Path(mutant.path).name
        default = source.removeprefix("debasher_").replace(".sh", ".bats")
        own = f"test/engine/{BATS_FILES.get(source, default)}"
        named = re.compile(rf"(?<![\w:]){re.escape(mutant.function)}(?![\w:])")
        return {file for file, text in self.texts.items()
                if file == own or named.search(text)}

    def select_tests(self, mutant):
        """Takes a mutant; returns the bats files of the tier for it."""
        near = self.list_near_files(mutant)
        return sorted(near if self.tier == "fast" else set(self.texts) - near)

    def check(self, runner, copy):
        """Takes the runner and a copy that holds the code as it is; runs
        there the files needed, and notes how long each one takes. Returns
        nothing. Raises ReportError when a test fails."""
        for file in sorted(self.needed):
            start = time.monotonic()
            status, output = runner.run(copy, ["bats", "-F", "tap", file], 3600)
            self.seconds[file] = time.monotonic() - start
            if status != 0:
                failures = "\n".join(line for line in output.splitlines()
                                     if not line.startswith("ok "))
                raise ReportError(f"{file}: the tests fail on the code as it "
                                  f"is:\n{failures}")

    def run_tests(self, runner, copy, tests):
        """Takes the runner, a copy and the bats files; returns the exit
        status, 0 when all pass, and the output."""
        # The quickest first, since the first failure ends the run
        files = sorted(tests, key=self.seconds.get)
        timeout = MIN_TIMEOUT + 2 * sum(self.seconds[file] for file in files)
        return runner.run(copy, ["bats", "-F", "tap", *files], timeout,
                          stop_at="not ok")


class RealSuite:
    """The tests that run the installed debasher_exec, all of them for every
    mutant of the engine."""

    name = "real runs"

    def __init__(self, tests, test_filter):
        self.tests = tests
        self.filter = f"({test_filter}) and {NO_SLURM}" if test_filter else NO_SLURM
        self.seconds = 0

    def select_tests(self, mutant):
        """Takes a mutant; returns the file of the tests, none for the API,
        which the engine does not run."""
        return [self.tests] if mutant.path.startswith("engine/") else []

    def check(self, runner, copy):
        """Takes the runner and a copy that holds the code as it is; runs
        the tests there. Returns nothing. Raises ReportError when a test
        fails or none is selected."""
        if not (copy / "bin" / "debasher_exec").exists():
            raise ReportError("the real tier needs bin/debasher_exec: run "
                              "make install with the top as prefix")
        start = time.monotonic()
        status, output = self.run_tests(runner, copy, [self.tests], 3600)
        self.seconds = time.monotonic() - start
        if status != 0:
            raise ReportError(f"{self.tests}: the tests fail on the code as "
                              f"it is, or none is selected:\n{output}")

    def run_tests(self, runner, copy, tests, timeout=None):
        """Takes the runner, a copy, the file of the tests and the time
        limit (by default, from how long the check took); returns the exit
        status, 0 when all pass, and the output."""
        command = [sys.executable, "-m", "pytest", "-q", "-x", "-p",
                   "no:cacheprovider", *tests, "-k", self.filter]
        return runner.run(copy, command,
                          timeout or MIN_TIMEOUT + 2 * self.seconds,
                          env={"DEBASHER_RUN_CHAOS_TEST": "1"})


# --- Trying the mutants ------------------------------------------------------


class Result:
    """What became of a mutant of a source file: its status, the tier that
    decided it and the test that failed, when they apply."""

    def __init__(self, source, mutant):
        self.source = source
        self.mutant = mutant
        self.status = UNTRIED
        self.tier = ""
        self.test = ""

    def needs_tests(self):
        """Returns True when no tier has detected the mutant so far."""
        return self.status not in (KILLED, TIMEOUT)

    def make_record(self):
        """Returns the result as a dict for the JSON file."""
        mutant = self.mutant
        return {
            "path": mutant.path, "function": mutant.function,
            "line": mutant.lines[0], "operator": mutant.operator,
            "change": mutant.change, "status": self.status,
            "tier": self.tier, "test": self.test,
        }


def make_suites(tier, results, options):
    """Takes a tier, the results and the options of the command line;
    returns the suites of the tier, each with the results it is for."""
    if tier == "real":
        engine = [r for r in results if r.mutant.path.startswith("engine/")]
        suite = RealSuite(options.real_tests, options.real_filter)
        return [(suite, engine)] if engine else []
    suites = []
    for part in SOURCE_DIRS:
        chosen = [r for r in results if r.mutant.path.startswith(f"{part}/")
                  and r.mutant.path.endswith(".py")]
        if chosen:
            suites.append((PytestSuite(part, tier), chosen))
    chosen = [r for r in results if r.mutant.path.endswith(".sh")]
    if chosen:
        suite = BatsSuite(tier)
        for result in chosen:
            suite.needed.update(suite.select_tests(result.mutant))
        suites.append((suite, chosen))
    return suites


def try_mutant(result, tier, suite, runner, copy):
    """Takes the result of a mutant, the tier, its suite, the runner and a
    copy; runs the tests of the suite for the mutant and updates the
    result. Returns nothing."""
    mutant = result.mutant
    tests = suite.select_tests(mutant)
    if not tests:
        if result.status == UNTRIED and isinstance(suite, PytestSuite):
            result.status = UNCOVERED
        return
    result.source.write(copy, mutant.text)
    try:
        status, output = suite.run_tests(runner, copy, tests)
    finally:
        result.source.write(copy, result.source.text)
        # What a killed test left there must not reach the next one
        shutil.rmtree(copy / "tmp", ignore_errors=True)
        (copy / "tmp").mkdir(exist_ok=True)
    if status == 0:
        result.status = SURVIVED
        return
    result.status = TIMEOUT if status == EXIT_TIMEOUT else KILLED
    result.tier = tier
    result.test = get_failed_test(output)


def run_tier(tier, results, options, runner, copies):
    """Takes a tier, the results of the mutants, the options, the runner and
    the queue of the copies that are free; tries there the mutants that no
    tier has detected. Returns nothing."""
    pending = [result for result in results if result.needs_tests()]
    for suite, chosen in make_suites(tier, pending, options):
        copy = copies.get()
        try:
            suite.check(runner, copy)
        finally:
            copies.put(copy)
        start = time.monotonic()

        def try_in_free_copy(result):
            copy = copies.get()
            try:
                try_mutant(result, tier, suite, runner, copy)
            finally:
                copies.put(copy)

        with ThreadPoolExecutor(options.jobs) as executor:
            done = executor.map(try_in_free_copy, chosen)
            try:
                for number, _ in enumerate(done, start=1):
                    if number % PROGRESS_STEP == 0:
                        print(f"{suite.name}: {number} of {len(chosen)} "
                              "mutants", file=sys.stderr)
            except BaseException:
                # Interrupted, or a mutant could not be tried: without this,
                # leaving the block would wait for all the others
                runner.stop()
                executor.shutdown(wait=False, cancel_futures=True)
                raise
        print(f"{suite.name}: {len(chosen)} mutants in "
              f"{time.monotonic() - start:.0f} s", file=sys.stderr)


def try_mutants(results, options):
    """Takes the results of the mutants, still untried, and the options;
    tries the mutants on every tier up to the last one asked for. Returns
    nothing."""
    runner = Runner(sandboxed=not options.no_sandbox)
    with tempfile.TemporaryDirectory(prefix="mutation.") as work_dir:
        copies = queue.Queue()
        sources = {result.source for result in results}
        for number in range(options.jobs):
            copy = Path(work_dir).resolve() / f"copy{number}"
            make_copy(copy)
            # The installation may be older than the code
            for source in sources:
                source.write(copy, source.text)
            copies.put(copy)
        for tier in TIERS[:TIERS.index(options.max_tier) + 1]:
            run_tier(tier, results, options, runner, copies)


# --- The report --------------------------------------------------------------


def format_row(name, results, tiers):
    """Takes the name of a row, its results and the tiers run; returns the
    row of the table."""
    killed = [sum(r.tier == tier for r in results) for tier in tiers]
    counts = [sum(r.status == status for r in results)
              for status in (SURVIVED, UNCOVERED, UNTRIED)]
    rate = f"{100 * sum(killed) / len(results):.0f}%"
    cells = [len(results), *killed, *counts]
    return "".join(f"{cell:>11}" for cell in cells) + f"{rate:>6}  {name}"


def print_report(results, options):
    """Takes the results and the options; prints the report. Returns
    nothing."""
    tiers = TIERS[:TIERS.index(options.max_tier) + 1]
    kind = "Point" if options.point else "Function"
    print(f"{kind} mutants, tiers: {', '.join(tiers)}")
    print()
    headings = ["mutants", *tiers, SURVIVED, UNCOVERED, UNTRIED]
    print("".join(f"{heading:>11}" for heading in headings) + "  rate  file")
    paths = sorted({result.mutant.path for result in results})
    for path in paths:
        own = [result for result in results if result.mutant.path == path]
        print(format_row(path, own, tiers))
    if len(paths) > 1:
        print(format_row("total", results, tiers))
    for status in (SURVIVED, UNCOVERED, UNTRIED, TIMEOUT):
        listed = [result for result in results if result.status == status]
        if listed:
            print(f"\n{status} ({len(listed)}):")
        for result in listed:
            mutant = result.mutant
            print(f"  {mutant.path}:{mutant.lines[0]}  {mutant.function}  "
                  f"[{mutant.operator}] {mutant.change}")


def parse_options():
    """Returns the options of the command line."""
    parser = argparse.ArgumentParser(
        description="Reports the faults that the tests would not notice.")
    parser.add_argument("paths", nargs="*", metavar="PATH",
                        help="source files, or engine or api (default: the "
                        "files that changed, see --since)")
    parser.add_argument("--point", action="store_true",
                        help="make point mutants instead of function mutants")
    parser.add_argument("--since", metavar="COMMIT",
                        help="mutate only what changed since COMMIT (HEAD by "
                        "default when no PATH is given)")
    parser.add_argument("--max-tier", choices=TIERS, default="fast",
                        help="last tier of tests to run (default: fast)")
    parser.add_argument("--real-tests", metavar="FILE",
                        default=DEFAULT_REAL_TESTS,
                        help="pytest file of the real tier, relative to the "
                        f"top (default: {DEFAULT_REAL_TESTS})")
    parser.add_argument("--real-filter", metavar="EXPR",
                        help="-k expression of the real tier")
    parser.add_argument("--jobs", type=int,
                        default=max(1, (os.cpu_count() or 1) - 2),
                        help="mutants to try at once (default: the CPUs "
                        "less two)")
    parser.add_argument("--json", metavar="FILE",
                        help="write every result there too")
    parser.add_argument("--no-sandbox", action="store_true",
                        help="run the tests unprotected from what a mutant "
                        "may do to your files and processes")
    options = parser.parse_args()
    if options.jobs < 1:
        parser.error("--jobs has to be at least 1")
    return options


def make_report(options):
    """Takes the options; makes the report and prints it. Returns nothing.
    Raises ReportError when it cannot be made."""
    if not options.no_sandbox and not can_restrict():
        raise ReportError(
            "this machine has no sandbox for the mutants (Landlock of Linux "
            "6.12 or later): --no-sandbox runs them unprotected, which only "
            "a disposable machine should do")
    since = options.since or (None if options.paths else "HEAD")
    changed = get_changed_lines(since) if since else None
    if options.paths:
        paths = list_source_paths(options.paths)
    else:
        paths = sorted(path for path in changed if (ROOT / path).exists())
    kind = "point" if options.point else "function"
    results = []
    for source in map(SourceFile, paths):
        lines = changed.get(source.path, set()) if since else None
        mutants = collect_mutants(source, kind, lines)
        if mutants:
            source.read_build()
        results += [Result(source, mutant) for mutant in mutants]
    if not results:
        print("No mutants: nothing to mutate in what was asked for"
              + (f", changed since {since}" if since else ""))
        return
    try_mutants(results, options)
    print_report(results, options)
    if options.json:
        records = [result.make_record() for result in results]
        Path(options.json).write_text(json.dumps(records, indent=1) + "\n")


def main():
    # As an interruption from the keyboard, so that the copies are removed
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        make_report(parse_options())
    except ReportError as error:
        sys.exit(f"mutation.py: {error}")
    except KeyboardInterrupt:
        sys.exit("mutation.py: interrupted")


if __name__ == "__main__":
    main()
