# Frontend (React Flow)

Web interface for the project, built with Vite + React + @xyflow/react.

## Development

```bash
npm install
npm run dev
```

The dev server serves the editor on port 5173 and forwards `/api/*` to the
server of the API on port 8000, which has to be running with a token, and
the editor has to be opened once with that token
(`http://localhost:5173/#token=<token>`). See "Running the web UI from the
sources" in `api/README.md` for the whole recipe, Claude Code included.

## Production build

Normally invoked from the top-level project `make`, but it can also be
run manually:

```bash
npm run build
```

The build also bundles the MCP server (`mcp/`), which imports the program
model of `src/models/`, into `mcp/dist/debasher_mcp.mjs`; `make install`
installs it with its `debasher_mcp` launcher. See "Editing a program from an
agent: the MCP server" in `doc/design_doc_webui.md`.

## CRAP report

```bash
npm run crap
```

runs the vitest suite with coverage and weighs the cyclomatic complexity of
every function of `src/` and of `mcp/src/`, the MCP server, against its test
coverage (its CRAP score). The report lists the logic functions (everything but
the views, the store and the MCP server included) whose score is above 30, and apart from them the functions of the
views (the `.tsx` files of `components/` and of the top of `src/`) whose
complexity is above 10: in a view, a high complexity points to logic that
belongs in `adapters/` or `store/`. See `scripts/crap_report.mjs` for the
details, and `make crap` at the top of the project for the report of the
Python code too.

## Depth of the modules

```bash
npm run module-depth
```

weighs, for every source file of `src/` and of `mcp/src/`, its lines of code
against the cost of its interface (the exports that other files import,
with their parameters, or the props of a component), and ends with the
layers of the web UI and the tools of the MCP server. See "Depth of the
modules" in `test/utils/README.md`, and `make module-depth` at the top of
the project for the reports of the engine and the API too.
