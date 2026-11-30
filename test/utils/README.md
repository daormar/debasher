# Code analysis tools

Reports that point to where the code most needs tests or a refactoring.
None of them is part of `make check`: they are reports, not tests, and
nothing fails when a function scores high. Each one is run from the top of
the project with its `make` target, or directly with the options its
`--help` describes.

| Target | Script | Measures | Needs |
|---|---|---|---|
| `make crap` | `crap_report.py`, `frontend/scripts/crap_report.mjs` | CRAP score of the Python code and of the frontend | the virtual environment of the API with `api/requirements-dev.txt`, and npm |
| `make bash-complexity` | `bash_complexity.py` | complexity of the Bash functions of the engine | Python 3 |
| `make hotspots` | `hotspots.py` | files both complex and often changed, in every language | Python 3, git |
| `make coupling` | `coupling.py` | files that change together in the same commits | Python 3, git |
| `make module-depth` | `module_depth.py`, `frontend/scripts/module_depth.mjs` | depth of the modules: code against the cost of their interface | Python 3, and npm for the frontend |
| `make duplication` | `duplication.py` | fragments and functions written twice, in every language | Python 3, git |

## CRAP score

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

## Complexity of the Bash functions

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

## Hotspots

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

## Change coupling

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

## Depth of the modules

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

### The frontend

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

## Duplication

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
