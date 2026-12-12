# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with
code in this repository. The preferences of a single contributor (how they
want commits handed over, their own review process) go in their own
`CLAUDE.local.md`, which is not tracked.

## What this is

DeBasher is a flow-based-programming extension for Bash: workflows ("programs")
are made of Bash (or Python/R/Perl/Groovy) functions ("processes") with named
input/output options; the way options connect across processes implicitly
defines the program's dependency graph, which the engine schedules and executes
(with fifo-based streaming between processes, plus optional conda/docker
environments per process). `frontend/` is a React Flow visual editor for
building and running these programs against a FastAPI backend (`api/`).

Repo layout: `engine/` (core Bash+Python engine), `api/` (FastAPI backend),
`frontend/` (Vite+React+@xyflow/react editor), `data/programs/` (example
DeBasher programs), `rtdocs/` (Sphinx docs, published to readthedocs), `test/`
(bats + pytest).

## Build & test commands

The project builds with GNU Autotools end-to-end; `frontend/` (npm) and the
Python virtualenv for `api/` are wired into that lifecycle rather than run
standalone in production.

```bash
./reconf              # only after editing configure.ac / any Makefile.am (needs autoconf/automake)
./configure
make                  # also builds frontend/dist via `npm ci && npm run build` if BUILD_FRONTEND
make check            # runs all three test suites below
make install
```

### Engine tests (bats)

`test/engine/*.bats` source the **built** engine artifacts (e.g.
`debasher_lib_utils`, produced by `engine/Makefile.am`'s suffix rule from
`debasher_lib_utils.sh`), not the `.sh` sources directly: `ENGINE_BUILDDIR` must
point at the built `engine/` dir:

```bash
ENGINE_BUILDDIR="$(pwd)/engine" bats test/engine                      # all
ENGINE_BUILDDIR="$(pwd)/engine" bats test/engine/lib_utils.bats       # one file
ENGINE_BUILDDIR="$(pwd)/engine" bats --filter "some test name" test/engine
```

### API tests (pytest)

`test/api/conftest.py` puts `api/` and the repo root on `sys.path` itself, so
tests run directly from the repo root, no install/venv activation required for
the api modules under test (only for running the server itself, see
`api/README.md`):

```bash
pytest test/api                                   # all
pytest test/api/test_program_import.py            # one file
pytest test/api/test_program_import.py::test_name # one test
```

Several modules need the dependencies of the API, installed in the project's
virtualenv (see `api/README.md`): `test/api/test_fs_browse.py` imports the
FastAPI router and is skipped when `fastapi` is not importable, and the modules
that save or load programs (`test_round_trip.py`, `test_webui_programs.py`,
`test_resident_model.py`) are skipped without pydantic 2. `make check` runs the
`pytest` that `./configure` was given or found on the `PATH`; to run everything,
configure it with the virtualenv's, which `config.status` then keeps:
`./configure --prefix=... PYTEST="$PWD/.venv/bin/pytest"` (or, for a single
run, `make check PYTEST="$PWD/.venv/bin/pytest"`).

### Frontend (frontend/)

```bash
npm install
npm run dev      # vite dev server; proxies /api/* to a FastAPI server on :8000
npm run build    # tsc -b && vite build -> dist/ (single-file bundle, see vite.config.ts)
npm run test     # vitest run
npm run lint     # oxlint
```

Type-check with `npx tsc -b` (the project's composite `tsconfig.json`): plain
`tsc --noEmit -p .` silently no-ops on this config and reports nothing.

Run the FastAPI backend standalone (needed for `npm run dev` to have something
to proxy to). It refuses to start without a token, and every request but those
for the page has to carry it (`Authorization: Bearer <token>`):

```bash
python3 -m venv .venv && source .venv/bin/activate && pip install -r api/requirements.txt
export DEBASHER_WEBUI_TOKEN=$(python3 -c 'import secrets; print(secrets.token_hex(24))')
uvicorn api.main:app --reload
```

Then open `http://localhost:5173/#token=<token>` once under `npm run dev` (the
Vite proxy forwards the header and adds none). `python3 -m api.serve --port
<port>` starts the backend as the installed `debasher_webui` does, printing
the address with the token and writing the token file that `debasher_mcp`
reads (see "Access to the backend: the token" in `doc/design_doc_webui.md`).

## Architecture

**engine/**: the Bash+Python execution engine. Each `debasher_lib_*.sh` (opts,
processes, process_spec, programs, modules, utils, ...) is installed/built to
the same name minus `.sh`. Scheduling is abstracted behind
`debasher_lib_sched*.sh`, with builtin and Slurm backends.
`debasher_exec`/`debasher_exec_process`/`debasher_exec_batch` drive execution.
Processes stream data to each other through FIFOs that the engine creates under
the output directory; `debasher_lib_mirror.sh` and `debasher_get_fifo_mirror`
implement the optional mirror of a FIFO (`--mirror`).

Cycles between processes are natively supported, but only at the FIFO/streaming
level, not in the scheduling dependency graph: in
`debasher::_get_procdeps_for_process_task` (`engine/debasher_lib_procdeps.sh`),
an option connected to another process's FIFO output
(`define_opt_from_proc_out`) defaults to dependency type "none" and is skipped
when no explicit `_define_opt_deps` deptype is given, so it never becomes an
edge in the topo-sorted scheduling graph (`debasher_lib_sched_topo_sort.sh`)
that would trip its cycle check. Only file-based output connections default to a
real scheduling dependency (`afterok`/`aftercorr`). This is why
`data/programs/debasher_cycle.sh` (two processes reading/writing each other's
FIFOs in a loop) works: both processes are scheduled as independent,
concurrently-launched tasks, and the cycle lives entirely in the FIFOs between
them, invisible to the scheduler.

A process is namespaced with dot-separated qualifiers (`org.namespace.name`) to
avoid name clashes between modules; each process is a set of
specifically-suffixed functions/methods (options definition, exec, document,
skip, conda/docker envs, etc., see `PROCESS_METHOD_*_SUFFIX` constants in
`api/debasher_constants.py`, which the API's script generation/import code keys
off of).

Every hand-edited engine source under `engine/` (and the top-level CLI tools
alongside it, e.g. `debasher_get_stdout.sh`, `debasher_exec.sh`) has a `.sh`
extension. `make` (via `engine/Makefile.am`'s suffix rule) builds each into a
same-named artifact with the `.sh` stripped (e.g. `debasher_get_stdout.sh` ->
`debasher_get_stdout`), prefixing it with a generated preamble of absolute tool
paths (`CAT`, `TAIL`, `SED`, ...), so a built script should reference
`"${CAT}"`, `"${TAIL}"`, etc. rather than calling `cat`/`tail` bare. These
built, extensionless artifacts are untracked and
regenerated by `make`; never hand-edit them, and always edit the `.sh` source
instead. The same source-vs-artifact split applies elsewhere in the tree
(`api/debasher_webui`, `configure`, the top-level `Makefile`, etc.): if a path
has no extension and a same-named `.sh`/`.in`/`.ac` sibling exists, the
extensionless one is a build product.

**api/** (FastAPI): REST backend, routed in `api/routers/` (`programs`,
`processes`, `execution`, `program_files`). It bridges the visual editor's JSON
model (`models.py`: `Program`, `ProgramProcess`, `ProgramOption`,
`OptionsHandler`, etc.) and real DeBasher Bash source: `program_import.py`
parses an existing module (via `doc_mod.py`/`markdown_parsing.py`, which read
the module's embedded documentation comments) into that model, and
`script_generation.py` does the reverse, emitting a runnable DeBasher script.
`script_generation.py` writes the layout of the module and leaves to
`option_handler_generation.py` the functions that define the options of each
process (the rule that writes each option, the fanout families, the four modes
of the options handler, the connections and their refusals), and to
`bash_text.py` the words and texts it writes (indentation, descriptions escaped
as text, paths and names as double-quoted words), and the reading back of the
words that the engine writes with `printf '%q'`. On import,
`option_handler_import.py` reads the options handler back from the `declare -f`
source of those functions, and `verbatim_source.py` recovers the source of each
function as its author wrote it, comments included, in place of the canonical
form of `declare -f`. `persistence.py` stores a program in its home directory as
its artifact: the topology file `program.yaml` and the process files it names,
beside the generated script and the files the engine writes; the local state of
the editor goes under `.debasher/`, where a `.debasher/program.json` of before
the artifact is still read when the home directory has no topology file, and
replaced by the artifact at the next save. `is_reserved_name()` there is the
single source of truth for which paths under the home directory are
engine-managed (dotfiles, `__dunder__` dirs, `command_line.sh`) versus user
files, and the program-files browser (`routers/program_files.py`) must respect
it. In production `main.py` also mounts the built frontend (`frontend/dist`, or
`DEBASHER_WEBUI_STATIC_DIR` when installed) as static files, so `debasher_webui`
serves both API and UI from one process.

**frontend/** (Vite + React + @xyflow/react): canvas-based visual editor: nodes
are processes, edges are option connections, mirroring the engine's own
dependency graph. Built as a single-file bundle (`vite-plugin-singlefile`), the
one file that the backend serves without the token; every client of the backend
sends its requests through `api/apiFetch.ts`, which adds the token. Source
layout under `src/`: `api/` (backend client), `adapters/` (model <-> canvas
conversion), `store/` (app state), `models/` (the types of the program model,
the functions on them and the other logic of the editor, free of React and of
the backend: no file but the tests imports React or a client of the backend, so
that the MCP server can import them; `models/purity.test.ts` checks it),
`components/`, `storage/`, `utils/`.

**data/programs/**: example DeBasher modules (fifo, conda, docker, dynamic
fanout, cycles, namespaces, etc.); useful as reference implementations when
working on the engine or on `program_import.py`/`script_generation.py`'s
handling of a given feature.

**rtdocs/**: Sphinx docs. Several `*_doc.md` files under `rtdocs/source/` are
generated from module doc-comments by `debasher_doc_mod`/`doc_mod.py` rather
than hand-written.

## Design documents

A design document (for example `doc/design_doc_resident.md`) is written and
maintained like a research article or a technical report, not like a pile of
notes.

- **Structure.** A title, an introduction that says what the document is for and
  how it is organized, sections and subsections with descriptive titles, a
  glossary of the terms it uses, and a section on future work.
- **Cross-references.** Headings carry no explicit section number: numbering
  by hand across an introduction, a glossary and a variable set of sections
  drifts out of sync (some sections numbered, some not, a renumbering missed
  somewhere). Cite a section by its name as it appears in the heading, or by
  the meaningful start of it when the full heading also carries a file path or
  a status note (`see "Input log"`, `the "Supervisor" class section` for a
  heading that goes on to name its own source file). A title's status note
  (done, in progress) is not part of the name and is never quoted in a
  reference. When a section is renamed, every reference to it is updated in
  the same change.
- **Terms.** A term is defined once, in the glossary, and used with that meaning
  everywhere. A new term goes into the glossary when it first appears.
- **Design, not process.** The document describes the design and the
  guarantees it gives today, not the history of how it got there: no dates of
  when something was fixed, no "confirmed"/"measured with a real run"
  narration, no "found on"/"checked with" notes. That belongs in commit
  messages and git history, not in the document.
- **Code and document move together.** The document is updated in the same
  commit as the code it describes. Code comments and tests state a guarantee in
  words and never cite section numbers or guarantee numbers (G5) of the
  document.

## Reviews after a change

The code is only one of the places that describe a feature, and the others
move with it, in the same commit. After a change to `engine/`, `api/`,
`frontend/` or `data/programs/` that alters what a user or an AI sees (a rule,
an option, a mode, a tool, an engine function, an example), run the reviewers
of the project in `.claude/agents/` that apply, in parallel, and act on their
findings before handing over the commit:

- `design-doc-reviewer`, after editing a `doc/design_doc_*.md`;
- `design-doc-sync-reviewer`, for the design documents against the code: what
  they now state wrongly or leave out, whether or not the change edited them;
  this one also applies to a change with no visible effect that alters how a
  part works (a mechanism, a state file, an order of steps, a test of a
  guarantee);
- `rtdocs-reviewer`, for the user documentation under `rtdocs/source`;
- `ai-guidance-reviewer`, for what an AI reads: the code prompts and templates
  of the web UI, the MCP tool descriptions, and the concepts and skills of the
  Claude Code plugin under `frontend/claude/plugin`;
- `design-spirit-reviewer`, when a Future work entry, a design document
  section or a plan proposes a feature, and after the code of a new feature
  lands: it judges the feature against the design criterion of the tool (the
  option and the key of a task as the two concepts, the component unmediated
  and runnable by hand, the network as data, no process alive to schedule)
  and proposes how to fit it in; it advises, it does not block. Run it on
  the proposal first, when changing course is cheap, and on the code after.

A refactor with no visible effect needs none of them, except
`design-doc-sync-reviewer` when it renames or moves something that a design
document names.

## New tests: seen to fail first

A test that passes on the correct code does not show that it would fail on
broken code. So every new test is first seen to fail: on a scratch copy of the
code, put back on purpose the fault that the test is meant to catch (a check
removed, a condition inverted, a step moved after another), run the test, and
see it fail; then restore the code and see it pass. Never leave the fault in
the repository: copy the file aside and copy it back. For a real run, the fault
goes into the installed copy (`lib/python*/site-packages`), restored the same
way. If the test still passes with the fault, either the test does not protect
that behaviour or the fault was not the one it targets: fix whichever it is.
Say in the summary of the batch which fault each test was seen to fail on.

## Style

### No dashes as punctuation

Do not use em dashes (—) anywhere in this repo's material (docs, comments,
commit messages, generated text, etc.), and do not use a double hyphen (two
hyphens in a row, usually with a space on each side) as a stand-in for one
either. The point is to avoid that stylistic device altogether, the dash that
sets off an aside or an interruption, whatever character is used to write it.
Use ":", "," or parentheses instead, or split the sentence in two.

This does not affect command-line flags (`--mirror`), the `--` that ends option
parsing in shell commands, or rows of hyphens used as a visual divider in
comments.

### English in the repo

Docs, code, comments and commit messages are written in English, whatever the
language of the conversation.

### Line width in Markdown

Markdown files (documentation, design documents, notes) are hard-wrapped: no
line is longer than 80 characters. Wrap paragraphs and list items at that width
and indent the continuation lines of a list item to align with its text. What
cannot be broken is the exception: headings, table rows, code blocks, and a line
that holds a single long token (a URL, a long code span). Files that a tool
generates (for example the `*_doc.md` files under `rtdocs/source/`) are left as
the tool writes them.

### Docstrings and comments in the code

Balance the two. A docstring (or the comment above a Bash or TypeScript
function) is short: what the function does, what it takes and what it returns,
said explicitly rather than left for the reader to infer from the signature or
the body, and what it raises or how it fails, as its caller sees it. The reason
for each step goes in a brief comment in the body, next to the step it explains,
not in the docstring. A reason that belongs to the caller (why the caller works
this way, what the caller does with the result) goes to the caller. A docstring
longer than the code it documents, over a body with no comment, is the sign that
the balance is off.

### Function names with a verb

The name of a new function says what it does, with a verb: `_get_node_filename`,
`_parse_port_field`, `_is_node_alive` (`is_`/`has_` for a predicate), as the
engine names its own (`debasher::_get_task_finished_filename`), not a noun such
as `_node_exec_dir` or `_silence_limit`, which leaves the reader to guess
whether it computes, reads, creates or checks something. The exceptions: a hook
named after its event (`on_node_down`, `_on_heartbeat`), the target of a thread
(`_check_loop`), a property, a test (`test_...`), a React component, named in
PascalCase after what it shows (`OptionEditor`), a React hook, whose name starts
with `use` (`useProgram`), and a name that is already part of the API of module
authors (`process_data`, `initialize_runtime`), which is not renamed to follow
this rule.

### Nested functions

A helper that needs nothing of the function that would hold it is a private
function of the module (or of the Python module), with what it uses passed as
arguments: it is read and tested on its own. A function is nested only when it
uses the variables of the one that holds it (a closure), and is then defined
right before its first use, with a name that follows the rule above. React
components are the usual exception: their handlers and callbacks need the props
and the state of the component, and live inside it.

### No chained conditional expressions

A conditional expression (`c ? a : b` in TypeScript, `a if c else b` in
Python) chooses between two values, never more: none holds another in one of
its branches. Three or more cases go into an `if`/`else if` with `let`, a
`switch`, a small function with a `return` per case, or a table (an object or
a dict from each key to its value), whichever reads best. In JSX, where only
expressions fit, the choice goes into a helper or a component of its own, or
into conditions joined by `&&` that exclude each other. oxlint enforces it in
the frontend (`eslint/no-nested-ternary`, in `frontend/.oxlintrc.json`).
