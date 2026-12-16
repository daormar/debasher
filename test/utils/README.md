---
title: Code analysis tools
fontsize: 11pt
geometry: margin=2cm
numbersections: true
toc: true
toc-depth: 2
---

Reports that point to where the code most needs tests or a refactoring.
None of them is part of `make check`: they are reports, not tests, and
nothing fails when a function scores high. Each one is run from the top of
the project with its `make` target, or directly with the options its
`--help` describes.

| Target | Script | Measures | Needs |
|------------------------|------------------------|------------------------------|------------------------------|
| `make crap` | `crap_report.py`, and `crap_report.mjs` in `frontend/scripts/` | CRAP score of the Python code, of the frontend and of the MCP server | the virtual environment of the API with its `requirements-dev.txt`, and npm |
| `make bash-complexity` | `bash_complexity.py` | complexity of the Bash functions of the engine | Python 3 |
| `make hotspots` | `hotspots.py` | files both complex and often changed, in every language | Python 3, git |
| `make coupling` | `coupling.py` | files that change together in the same commits | Python 3, git |
| `make module-depth` | `module_depth.py`, and `module_depth.mjs` in `frontend/scripts/` | depth of the modules: code against the cost of their interface | Python 3, and npm for the frontend |
| `make duplication` | `duplication.py` | fragments and functions written twice, in every language | Python 3, git |
| `make mutation` | `mutation.py` | the faults that the tests of the API and the engine would not notice | the virtual environment of the API with its `requirements-dev.txt`, bats, a built engine, Linux 6.12 |

# CRAP score

The CRAP score (Change Risk Anti-Patterns) of a function weighs its
cyclomatic complexity against its test coverage:

    CRAP(f) = comp(f)^2 * (1 - cov(f))^3 + comp(f)

Above 30, a function is too complex for how little it is tested. With full
coverage the score equals the complexity, so a function whose complexity is
above 30 stays above the threshold however well it is tested: only splitting
it helps.

`crap_report.py` runs a pytest suite under coverage and measures the
complexity with radon; `make crap` runs it on the API and on the Python part
of the engine. The frontend has a report of its own, `npm run crap` (see
`frontend/README.md`), which `make crap` runs next. The engine tests that run
the real `debasher_exec` are only measured with `DEBASHER_RUN_CHAOS_TEST=1`.

# Complexity of the Bash functions

Bash has no CRAP score here, since nothing measures its coverage, but the
complexity of a function says on its own when it is worth splitting.
`bash_complexity.py` lists, for every function of `engine/*.sh` whose
complexity is above 10 (`--top N` for the N most complex instead):

- **CC**: the cyclomatic complexity, one plus the decision points (`if`,
  `elif`, loops, `case` items but a final `*)`, `&&` and `||`);
- **lines** and **depth**: the size of the body and its deepest nesting;
- **tests**: how many files of `test/engine/` name the function. It counts
  direct mentions only, so 0 means that no test calls it directly, not that
  no test reaches it.

Its parser follows the style of the engine (`name()`, a function ending at
the `}` with the indentation of its start) rather than the whole Bash
grammar: enough to rank functions, not to measure them exactly.

# Hotspots

A complex file that nobody touches is a latent risk; a complex file that
changes all the time is where bugs concentrate and where a refactoring pays
back most. `hotspots.py` ranks the source files of `engine/`, `api/` and
`frontend/src/` by the number of commits that changed them in the last year
(`--since` for another period; renames are followed) times their
indentation complexity: the sum over their lines of code of the
indentation level, which grows with size and nesting and does not depend on
the language. Tests are left out unless `--include-tests` is given.

It works at the level of files. For the functions of a hotspot, look at the
other two reports.

# Change coupling

Two files that keep changing in the same commits depend on each other,
whether or not the code says so. `coupling.py` counts, for every pair of
source files of `engine/`, `api/` and `frontend/src/`, the commits of the
last year that changed both (**shared**; `--since` for another period,
renames are followed, as in the hotspots) and its **degree**: shared over
the mean of the commits of each file, as a percentage. At 100, neither file
ever changes without the other.

The measure is one of coupling; it reads as one of cohesion through where
the two files lie, the **span** of the pair:

- `dir`: same directory. Files that change together inside a module are
  what a cohesive module looks like.
- `part`: same part of the code (engine, api, frontend), different
  directory.
- `cross`: different parts of the code. A responsibility spread over
  several places, or an implicit contract between them (the API and its
  client in the frontend, for instance): the pairs worth looking at.
- `test`: a test and a file that is not one, which is expected. Tests are
  left out unless `--include-tests` is given.

`--span` (which may be repeated) lists only the pairs of a span, for
instance `--span cross --span part`, since the engine is a single directory
and its `dir` pairs fill the first rows otherwise. To leave out noise, a
pair is listed with at least 5 shared commits (`--min-shared`), a degree of
at least 30% (`--min-degree`) and 5 commits of each file (`--min-revs`),
and commits that changed more than 30 files of the report
(`--max-changeset`), such as a mass rename or reformatting, are not
counted.

The report ends with the **sum of coupling** of each file: for every commit
that changed it, how many other files the commit also changed. A file with a
high sum drags changes elsewhere; crossed with the hotspots, it tells whether
a hotspot also spreads its changes.

# Depth of the modules

A deep module, in the sense of John Ousterhout (*A Philosophy of Software
Design*), hides a lot of implementation behind a small interface; a shallow
one is almost all interface, and its callers pay for what it saves them.
`module_depth.py` weighs the two for every file of three libraries, each in
a report of its own: the Bash library of the engine
(`engine/debasher_lib_*.sh`), its Python runtime library
(`engine/debasher_runtime_*.py`) and the API (`api/*.py`,
`api/routers/*.py`). Given files or directories instead, it reports their
Bash and Python modules apart. The frontend has a report of its own,
`frontend/scripts/module_depth.mjs` (see "The frontend" below), which
`make module-depth` runs next. Rows go from the shallowest module:

- **code**: the lines of code of the module, without blank lines, comments
  or docstrings. It stands for what the module implements.
- **names**: the functions of the module (in Python, also its classes) that
  another file uses. The interface is what other files use, not what the
  names say: a function with a leading `_` that another file calls is
  interface all the same, and one without it that nobody calls is not.
- **params**: the parameters of those names, since a function that takes
  four costs its caller more than one that takes none. In Bash they are the
  positional parameters that the body reads, plus one if it takes `"$@"`.
  A Python class adds the parameters of its constructor and, for each public
  method, one plus its parameters.
- **state**: the variables of the module that other files share and that
  some function writes. In Bash, the globals: variables in capitals,
  declared at the top level or with `declare -g`. In Python, the module
  variables that a function rebinds with `global`. Shared state couples
  modules more than any call, so it counts as interface.
- **const**: the shared variables that no function writes. They are shown,
  but not counted: a constant costs its reader little.
- **I**: the cost of the interface, names + params + state.
- **depth**: code / I. A low depth is a shallow module. A module whose
  interface costs nothing (no other file uses it, or only its constants)
  shows `-`.

Who uses a module are the other modules of the report and the clients: the
Bash or Python files under `engine`, `api`, `data` and `sdk` (`--clients`
for others). Tests are not clients, nor are the installed copies under
`share` and `lib`. Python imports are followed whatever their form
(`from .models import Program`, `from . import models`, `import
api.models`). These rows measure the design inside the library, as its
maintainers see it.

The last row, the **facade for authors**, measures the library as its
users see it: all the modules taken as one, whose interface is what an
author of programs has to know. That is the functions the library declares
public (in Bash, those without a leading `_` after the namespace, the ones
`debasher::list_public_functions` lists; in Python, those in an
`__all__`), plus any other name that author code uses: the programs under
`data` (`--authors` for others). Bash authors call the public functions
without the namespace, through the one line wrappers that the library
defines (`f() { debasher::f "$@"; }`), and a call to a wrapper counts as
one to the function.

`-v` lists the names and the state of each module, and for the facade two
lists that compare what the library declares with what authors use: the
public names that no author code uses (a function public by name but used
only inside the engine, or a part of the facade that no example shows),
and the names with a leading `_` that author code uses (a function that is
public in fact).

The API is used over HTTP rather than imported, so its last row is the
**HTTP facade** instead: every endpoint (a FastAPI route, `@router.post(...)`,
with the prefix of its router), and as its parameters what a client passes
it: one per parameter of the path or the query, and the fields of a request
model (a model named `...Request`) received as body. Any other model, such
as the program, counts as one: the client sends whole an object it already
holds. Parameters that FastAPI fills (`Depends`, the request itself) are
not counted. Each endpoint also counts in the interface of its router file,
so that a router is not taken for a module nobody uses. `-v` lists the
endpoints whose path no file of the HTTP clients names: the frontend and the
MCP server, `frontend/src` and `frontend/mcp/src` (`--http-clients` for
others), tests left out.

The measure is a heuristic, as Ousterhout's own notion is: lines of code
stand for functionality, and the informal part of an interface (the order
of the calls, the files expected on disk) is not seen. Its parsers are line
based for Bash (the one of the complexity report) and use `ast` for Python.
It ranks modules to look at; it does not grade them.

## The frontend

`frontend/scripts/module_depth.mjs` (`npm run module-depth` in `frontend/`)
gives the same columns for every source file of the web UI (`src/`) and of
the MCP server (`mcp/src/`), tests left out. It reads them with the
TypeScript checker, so the interface of a file is exactly the exports that
another file imports, a namespace import or a re-export included. What a
name costs follows the Python report:

- a function counts its parameters;
- a React component (a function in PascalCase of a `.tsx` file) counts its
  props instead, those the frontend declares: props declared by a library,
  such as the edge props of React Flow, are passed by the library and count
  as one;
- a hook (a function named `use...`) adds the properties of the object it
  returns, which is what its callers have to know of it: the hook of the
  store is the widest interface of the web UI;
- a class counts its constructor and, for each public method, one plus its
  parameters;
- a type (an interface, a type alias, an enum) is one name with no
  parameters, as a data class is in Python: a module of types is all
  interface by nature, and counting its fields would only rank the models
  first;
- a `let` exported is state, any other exported value a constant.

The facade of the web UI is a table of its layers, the directories of
`src/` (`adapters`, `api`, `components`, `models`, `storage`, `store`,
`utils`, and the files at its top): each layer taken as one module, whose
interface is what the other layers and the MCP server import of it. It says
whether a layer hides its work from the others, as the store should from
the components. The facade of the MCP server is its MCP tools, each with
the properties of its input, which is what an agent has to know.

# Duplication

Code copied and then adapted is a fix that has to be made twice, and the
second copy is the one that gets forgotten. `duplication.py` looks for it in
the source files of `engine/`, `api/`, `frontend/src/`, `frontend/mcp/src/`
and `sdk/` (tests are left out unless `--include-tests` is given), in two
ways:

- **Clones**: fragments of at least 60 tokens (`--min-tokens`) that are the
  same code in two places, whether in two files or in one. A clone is
  **exact** when the tokens are the same, and **renamed** when the
  identifiers differ but map one to one between the two fragments: a name
  on one side always stands for the same name on the other. In both kinds
  at least half of the identifiers and literals (`--min-same`) are the same
  on both sides, so that two interfaces with different fields, or two runs
  of `echo` with different texts, are not taken for a copy. Comments,
  whitespace and import statements do not count, and a clone that mostly
  repeats a longer one, shifted by a few tokens, is not listed again.
- **Similar functions**: pairs of functions whose bodies share at least 70%
  (`--min-similarity`) of their sequences of 5 tokens, counted as many times
  as they appear (a weighted Jaccard similarity). This finds what a clone
  misses: a copy with lines added, removed or changed. Functions under 40
  tokens (`--min-function-tokens`) are left out, since short ones are
  alike by nature.

Each pair carries its **span**, as in the change coupling (`dir`, `part`,
`cross`, `test`), and `--span` lists only the pairs of a span: a `cross`
clone is a rule written in two parts of the code, which drift apart. The
report starts with the lines of code of each part that lie in some clone,
and ends with the files with most such lines.

Files are tokenized by language: Python with its `tokenize` module, Bash
and TypeScript with scanners of their own that know quotes, comments,
here-documents and template strings. Functions are found with `ast` in
Python, with the parser of the complexity report in Bash, and in
TypeScript as function declarations, functions assigned to a variable and
methods. A copy written in other words, the same logic with other code, is
not seen: that one is left to a reading of the code.

# Mutation

The coverage says which code the tests execute, not whether they would
notice that it is wrong. `mutation.py` asks that: it puts one fault at a time
in a copy of the code, runs the tests that reach it, and lists the faults
that no test fails on. It measures the Bash and Python code of `engine/` and
the Python code of `api/`; the frontend has no such report.

## Terms

- **mutant**: a copy of the code with a single fault put in it on purpose.
  There are two kinds:
  - **function mutant** (the default): the body of a function is emptied. It
    asks whether any test notices that the function does nothing. There is
    one for each function. The literature calls this extreme mutation.
  - **point mutant** (`--point`): one condition, call or exit is changed. It
    asks whether any test notices that this detail is wrong. There are many
    for each function.
- **operator**: the rule that makes a mutant (see "Operators").
- **tier**: a group of tests by what they cost, `fast`, `slow` or `real`
  (see "Tiers").
- **status** of a mutant, one of:
  - **killed**: some test fails with it. In the table, each tier has the
    number of mutants that it killed.
  - **timeout**: the tests did not end in time, typically for a loop without
    end. It counts as killed, and is listed apart.
  - **survived**: the tests chosen for it all pass.
  - **uncovered**: no test of the tiers run executes its lines. It is a lack
    of coverage, not a weak test. Only Python has this status, since nothing
    measures the coverage of Bash.
  - **untried**: no test was chosen for it. In Bash, a source file without a
    bats file of its own, whose function no bats file names.
- **rate**: the mutants killed, timeouts included, over all of them.
- **check**: a run of the tests on the code as it is, before any mutant. The
  report stops when a test fails there, since it would then kill every
  mutant.

What a **survivor** means takes reading the code. It is one of:

- **gap**: a test is missing, or does not check enough.
- **equivalent**: the mutant behaves as the original does, so no test can
  tell them apart.
- **dead code**: the mutant survives because the code has no effect.
- **irrelevant**: what changes is not worth a test.

Equivalent and irrelevant mutants keep the rate under 100%, which is not a
goal. The list of survivors is the result; the rate only compares a file with
itself over time.

The fault that a new test has to be seen to fail on is a mutant too, chosen
by who writes the test. The report does not replace it: no operator moves a
step after another one, or breaks a protocol between two processes.

## Operators

| Operator | What it does | Languages |
|------------|--------------------------------------------------------------------------|--------------|
| `empty` | empties the body of a function: `return None` in Python (nothing to iterate in a generator), `return 0` as the first command in Bash | both |
| `negate` | negates the condition of an `if`, in Python also of a `while` or a conditional expression | both |
| `boolop` | `and` for `or`, `&&` for <code>&#124;&#124;</code>, and the other way round | both |
| `compare` | `==` for `!=`, `is` for `is not`, `in` for `not in`, `-z` for `-n`, `-eq` for `-ne`, and the other way round | both |
| `bound` | `<` for `<=`, `-gt` for `-ge`, and the other way round | both |
| `return` | `True` for `False`, or a status of 0 for another, and the other way round | both |
| `del-call` | removes a call whose result is not used: in Python, unless it prints or logs; in Bash, a line that calls a `debasher::` function | both |
| `del-jump` | removes a `continue` or a `break` | both |
| `del-raise` | removes a `raise` | Python |
| `filter` | removes the condition of a comprehension | Python |

Only the code inside functions is mutated. In Bash, the code within quotes
is not, which leaves out a command substitution within double quotes.

## Tiers

| Tier | Python | Bash |
|--------|----------------------------------------------|----------------------------------------------|
| `fast` | the tests that execute the lines of the mutant, but those of the slow files | the bats file of the source file, and those that name the function |
| `slow` | the same, of the slow files (`SLOW_TEST_FILES` in the script) | every other bats file |
| `real` | in the engine, runs of the installed `debasher_exec` | the same |

`--max-tier` gives the last tier to run (default: `fast`), and only the
mutants that a tier does not kill go to the next one. So the column of each
tier says what only that tier protects: a function that only the `real` tier
kills is one that `make check` does not protect, since it skips the real
runs.

In Bash the `fast` tier chooses the tests by name, so a function that is only
called by others, as most of `debasher_lib_args.sh` is, tends to survive
it: run its file with `--max-tier slow` before reading the survivors.

In Python, the check runs the tests of the tier under coverage, which tells
the tests that execute each line, in the Python processes that they start
too when those have coverage installed. A test that reaches a line through a
Bash tool of the engine is not seen, so an `uncovered` mutant may have one.

The `real` tier takes `test/engine/test_exec_run.py` by default
(`--real-tests` for another file) and runs it whole for every mutant left,
which takes minutes each time: name a few source files and give a `-k`
expression with `--real-filter`. It tries the installation, so it needs
`make install` with the top of the project as prefix. The tests whose name
has `slurm` are left out, since a job runs out of the sandbox.

## Sandbox

A mutant is broken code that is run, and the engine removes directories and
signals processes. So each job works on a copy of the project under the
temporary directory, and `mutation_sandbox.py` runs its tests with Landlock:
they can write only in that copy and in `/dev`, and signal only their own
processes. The network and reading are not limited. Landlock takes no
privileges, and Linux 6.12 or later to limit signals. Without it, the report
refuses to start unless `--no-sandbox` is given, which only a disposable
machine should do.

## Use

    make mutation                           # what is not committed yet
    make mutation MUTATION_ARGS="--since HEAD~3 --point"
    .venv/bin/python test/utils/mutation.py --point api/topology.py
    .venv/bin/python test/utils/mutation.py --max-tier real \
        --real-filter "fifo" engine/debasher_lib_procdeps.sh

`--since COMMIT` mutates only the functions, or with `--point` the lines, that
the working tree has changed since a commit. Without files to mutate it is
`--since HEAD`: the quick way to look at a change before committing it. The
whole code has to be asked for (`mutation.py api engine`), since the function
mutants alone take about an hour, most of it for the Bash code. `--json FILE`
writes every result, with the test that killed each mutant. The tests run
several at once (`--jobs`), so one that depends on the time may fail for the
load of the machine and kill a mutant that deserved to survive: run the file
again with `--jobs 1` when a result surprises.
