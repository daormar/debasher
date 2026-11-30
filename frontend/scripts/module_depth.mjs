// Depth of the modules of the frontend, in the sense of Ousterhout.
//
// The same report that test/utils/module_depth.py gives for the engine and
// the API: for every source file, its lines of code against the cost of its
// interface, which is what other files import of it:
//
// - code: lines of code, without blank lines or comments;
// - names: the exports of the file that another file imports;
// - params: what a user of those names has to know. A function counts its
//   parameters; a React component (a function in PascalCase of a .tsx
//   file) the properties of its props instead; a hook (`use...`) adds the
//   properties of the object it returns; a class its constructor and, for
//   each public method, one plus its parameters. A type (an interface, a
//   type alias, an enum) is one name with no parameters, as a data class is
//   in the Python report: a module of types is all interface by nature;
// - state: exported variables declared with `let`, which other files see
//   change;
// - const: other exported values. Shown, not counted;
// - I: names + params + state; depth: code / I.
//
// Two libraries are reported: the web UI (src/) and the MCP server
// (mcp/src/), which imports some modules of the web UI. Each one ends with
// its facade:
//
// - for the web UI, a table of its layers (the directories of src/:
//   adapters, api, components, models, storage, store, utils, and the files
//   at the top), each taken as one module whose interface is what the other
//   layers and the MCP server import of it;
// - for the MCP server, its MCP tools, each with the properties of its
//   input, which is what an agent has to know.
//
// Tests are not clients. The types come from the TypeScript checker, run
// over both libraries with the options of tsconfig.app.json.
//
// Usage: node scripts/module_depth.mjs [-v]
//
// Run it from frontend/ (npm run module-depth). -v lists the names of each
// module.

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { parseArgs } from "node:util";
import ts from "typescript";

const FRONTEND_DIR = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const SRC_DIR = path.join(FRONTEND_DIR, "src");
const MCP_DIR = path.join(FRONTEND_DIR, "mcp", "src");
const SKIPPED_DIRS = new Set(["test", "node_modules", "__pycache__"]);

// Takes a directory; returns the .ts and .tsx files under it, tests (a
// `.test.` in the name, or a `test` directory) left out.
function findSourceFiles(dir) {
  const found = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const file = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      if (!SKIPPED_DIRS.has(entry.name)) found.push(...findSourceFiles(file));
    } else if (/\.tsx?$/.test(entry.name) && !entry.name.includes(".test.")
        && !entry.name.endsWith(".d.ts")) {
      found.push(file);
    }
  }
  return found.sort();
}

// Takes the files to analyse; returns a TypeScript program over them with
// the compiler options of the web UI.
function createProgram(files) {
  const configFile = path.join(FRONTEND_DIR, "tsconfig.app.json");
  const { config } = ts.readConfigFile(configFile, ts.sys.readFile);
  const { options } = ts.parseJsonConfigFileContent(config, ts.sys, FRONTEND_DIR);
  return ts.createProgram(files, { ...options, noEmit: true });
}

// Takes a source file; returns how many of its lines hold a token of code,
// comments and blank lines left out.
function countCodeLines(sourceFile) {
  const scanner = ts.createScanner(ts.ScriptTarget.Latest, true,
    sourceFile.languageVariant, sourceFile.text);
  const lines = new Set();
  for (let kind = scanner.scan(); kind !== ts.SyntaxKind.EndOfFileToken; kind = scanner.scan()) {
    const first = sourceFile.getLineAndCharacterOfPosition(scanner.getTokenStart()).line;
    const last = sourceFile.getLineAndCharacterOfPosition(scanner.getTokenEnd()).line;
    for (let line = first; line <= last; line++) lines.add(line);
  }
  return lines.size;
}

// Takes the checker and a symbol; returns the symbol it stands for, through
// an import or a re-export.
function resolveSymbol(checker, symbol) {
  return symbol.flags & ts.SymbolFlags.Alias ? checker.getAliasedSymbol(symbol) : symbol;
}

// Takes the checker and a source file; returns its exports, resolved, as
// a Map from symbol to exported name.
function getExports(checker, sourceFile) {
  const moduleSymbol = checker.getSymbolAtLocation(sourceFile);
  const exports = new Map();
  if (!moduleSymbol) return exports;
  for (const symbol of checker.getExportsOfModule(moduleSymbol)) {
    exports.set(resolveSymbol(checker, symbol), symbol.name);
  }
  return exports;
}

// Takes the checker and a source file; returns the symbols declared in
// other files that its code names (through an import, a namespace import
// or a re-export).
function findUsedSymbols(checker, sourceFile) {
  const used = new Set();
  const visit = (node) => {
    if (ts.isIdentifier(node)) {
      const symbol = checker.getSymbolAtLocation(node);
      if (symbol) {
        const target = resolveSymbol(checker, symbol);
        const declaration = target.declarations?.[0];
        if (declaration && declaration.getSourceFile() !== sourceFile) used.add(target);
      }
    }
    ts.forEachChild(node, visit);
  };
  visit(sourceFile);
  return used;
}

// Takes the checker and a type; returns how many properties a user of the
// type has to know: those of an object type, 0 for a primitive, an array
// or a function.
function countTypeProperties(checker, type) {
  if (!(type.flags & ts.TypeFlags.Object) || checker.isArrayType(type)
      || type.getCallSignatures().length) return 0;
  return type.getProperties().length;
}

// Takes a class declaration; returns the parameters of its constructor
// plus, for each public method, one and its parameters.
function countClassParams(declaration) {
  let count = 0;
  for (const member of declaration.members) {
    const modifiers = ts.getCombinedModifierFlags(member);
    if (ts.isConstructorDeclaration(member)) {
      count += member.parameters.length;
    } else if (ts.isMethodDeclaration(member) && member.name
        && !(modifiers & (ts.ModifierFlags.Private | ts.ModifierFlags.Protected))
        && !ts.isPrivateIdentifier(member.name)) {
      count += 1 + member.parameters.length;
    }
  }
  return count;
}

// Takes the checker, the name, the declaration and the call signature of a
// function; returns what its caller has to know: the properties of the
// props declared by the frontend for a component, the parameters
// otherwise, plus the properties of the object a hook returns.
function countFunctionParams(checker, name, declaration, signature) {
  const isComponent = /^[A-Z]/.test(name) && declaration.getSourceFile().fileName.endsWith(".tsx");
  let count = signature.parameters.length;
  if (isComponent && signature.parameters.length > 0) {
    const props = checker.getTypeOfSymbolAtLocation(signature.parameters[0], declaration);
    // Props that a library declares (the edge props of React Flow) are
    // passed by the library, not by our code: they count as one
    const own = props.getProperties().filter((p) => p.declarations?.some(
      (d) => !d.getSourceFile().fileName.includes("node_modules")));
    count = Math.max(own.length, 1);
  }
  if (/^use[A-Z]/.test(name)) count += countTypeProperties(checker, signature.getReturnType());
  return count;
}

// Takes the checker, an exported symbol and its name; returns its kind in
// the interface ("def", "state" or "const") and the parameters it costs.
function measureExport(checker, symbol, name) {
  const declaration = symbol.valueDeclaration ?? symbol.declarations?.[0];
  if (!declaration) return { kind: "def", params: 0 };
  if (ts.isInterfaceDeclaration(declaration) || ts.isTypeAliasDeclaration(declaration)
      || ts.isEnumDeclaration(declaration)) {
    return { kind: "def", params: 0 };
  }
  if (ts.isClassDeclaration(declaration)) {
    return { kind: "def", params: countClassParams(declaration) };
  }
  const type = checker.getTypeOfSymbolAtLocation(symbol, declaration);
  const signature = type.getCallSignatures()[0];
  if (signature) {
    // A default export is named after its declaration, which says whether
    // it is a component or a hook
    const ownName = declaration.name && ts.isIdentifier(declaration.name)
      ? declaration.name.text : name;
    return { kind: "def", params: countFunctionParams(checker, ownName, declaration, signature) };
  }
  if (ts.isVariableDeclaration(declaration)) {
    const isLet = !(declaration.parent.flags & ts.NodeFlags.Const);
    return { kind: isLet ? "state" : "const", params: 0 };
  }
  return { kind: "def", params: 0 };
}

function createModule(name) {
  return { name, code: 0, names: [], state: [], const: [] };
}

// Takes a module and an entry of its interface; adds the entry to the
// column its kind goes to.
function addEntry(module, entry) {
  if (entry.kind === "def") module.names.push([entry.name, entry.params]);
  else if (entry.kind === "state") module.state.push(entry.name);
  else module.const.push(entry.name);
}

function getInterfaceCost(module) {
  return module.names.length + module.names.reduce((s, [, p]) => s + p, 0) + module.state.length;
}

function getDepth(module) {
  const cost = getInterfaceCost(module);
  return cost ? module.code / cost : null;
}

// Takes the layer a file of the web UI belongs to: the directory of src/
// that holds it, or "(top)" for a file at the top of src/.
function getLayer(file) {
  const parts = path.relative(SRC_DIR, file).split(path.sep);
  return parts.length > 1 ? parts[0] : "(top)";
}

// Takes the source file of the MCP tools; returns each tool defined with
// `tool("name", description, { input }, ...)` as [name, properties of its
// input].
function findMcpTools(sourceFile) {
  const tools = [];
  const visit = (node) => {
    if (ts.isCallExpression(node) && ts.isIdentifier(node.expression)
        && node.expression.text === "tool" && node.arguments.length >= 3
        && ts.isStringLiteral(node.arguments[0])) {
      const input = node.arguments[2];
      tools.push([node.arguments[0].text,
        ts.isObjectLiteralExpression(input) ? input.properties.length : 1]);
    }
    ts.forEachChild(node, visit);
  };
  visit(sourceFile);
  return tools;
}

// Takes the module rows, the facade rows, their titles and -v; prints the
// report of a library.
function printReport(title, modules, facadeTitle, facade, verbose) {
  const relative = (name) => path.isAbsolute(name) ? path.relative(FRONTEND_DIR, name) : name;
  const printRow = (m) => {
    const depth = getDepth(m);
    const params = m.names.reduce((s, [, p]) => s + p, 0);
    console.log(
      `${String(m.code).padStart(6)} ${String(m.names.length).padStart(5)} `
      + `${String(params).padStart(6)} ${String(m.state.length).padStart(5)} `
      + `${String(m.const.length).padStart(5)} ${String(getInterfaceCost(m)).padStart(5)} `
      + `${(depth === null ? "-" : depth.toFixed(1)).padStart(6)}  ${relative(m.name)}`);
    if (verbose) {
      for (const [n, p] of m.names) console.log(`${"".padEnd(42)}name  ${n} (${p})`);
      for (const n of m.state) console.log(`${"".padEnd(42)}state ${n}`);
    }
  };
  // A module with no interface goes last: its depth is not defined
  const rank = (rows) => [...rows].sort((a, b) => {
    const da = getDepth(a), db = getDepth(b);
    if (da === null || db === null) return (da === null) - (db === null);
    return da - db;
  });
  const header = `${"code".padStart(6)} ${"names".padStart(5)} ${"params".padStart(6)} `
    + `${"state".padStart(5)} ${"const".padStart(5)} ${"I".padStart(5)} `
    + `${"depth".padStart(6)}  module`;
  console.log(`Depth of the ${title}`);
  console.log(header);
  rank(modules).forEach(printRow);
  console.log("-".repeat(60));
  console.log(facadeTitle);
  rank(facade).forEach(printRow);
  console.log();
}

const LEGEND = `\
Columns (see test/utils/README.md):
  code    lines of code, without blank lines or comments
  names   exports that another file imports (tests are not clients)
  params  parameters of those names; the props of a component, plus the
          properties of what a hook returns; a type has none
  state   exported let variables
  const   other exported values; shown, not counted
  I       cost of the interface: names + params + state
  depth   code / I; low means a shallow module, "-" one whose interface
          costs nothing
The facade of the web UI takes each layer (directory of src/) as one
module, whose interface is what other layers and the MCP server import of
it; the facade of the MCP server is its tools, with the properties of the
input of each one.`;

function main() {
  const { values } = parseArgs({ options: { verbose: { type: "boolean", short: "v" } } });
  const webFiles = findSourceFiles(SRC_DIR);
  const mcpFiles = findSourceFiles(MCP_DIR);
  const program = createProgram([...webFiles, ...mcpFiles]);
  const checker = program.getTypeChecker();

  // For each analysed file: its code, its exports and the files that use
  // each export
  const files = [...webFiles, ...mcpFiles];
  const exportsOf = new Map();
  const users = new Map();
  const code = new Map();
  for (const file of files) {
    const sourceFile = program.getSourceFile(file);
    code.set(file, countCodeLines(sourceFile));
    exportsOf.set(file, getExports(checker, sourceFile));
  }
  for (const file of files) {
    for (const symbol of findUsedSymbols(checker, program.getSourceFile(file))) {
      if (!users.has(symbol)) users.set(symbol, new Set());
      users.get(symbol).add(file);
    }
  }

  // The rows of the files of a library, each export that some other file
  // uses counted in its file
  const measureFiles = (libraryFiles) => libraryFiles.map((file) => {
    const module = createModule(file);
    module.code = code.get(file);
    for (const [symbol, name] of exportsOf.get(file)) {
      if (users.has(symbol)) addEntry(module, { name, ...measureExport(checker, symbol, name) });
    }
    return module;
  });

  // The layers of the web UI, each export counted in its layer when a file
  // of another layer (or of the MCP server) uses it
  const layers = new Map();
  for (const file of webFiles) {
    const layer = getLayer(file);
    if (!layers.has(layer)) layers.set(layer, createModule(`layer ${layer}`));
    const module = layers.get(layer);
    module.code += code.get(file);
    for (const [symbol, name] of exportsOf.get(file)) {
      const outside = [...(users.get(symbol) ?? [])].some(
        (user) => !webFiles.includes(user) || getLayer(user) !== layer);
      if (outside) addEntry(module, { name, ...measureExport(checker, symbol, name) });
    }
  }

  // The MCP tools, as one module whose names are the tools
  const tools = createModule("MCP tools");
  tools.code = mcpFiles.reduce((s, f) => s + code.get(f), 0);
  for (const file of mcpFiles) tools.names.push(...findMcpTools(program.getSourceFile(file)));

  printReport("web UI (src)", measureFiles(webFiles), "Layers", [...layers.values()],
    values.verbose);
  printReport("MCP server (mcp/src)", measureFiles(mcpFiles), "MCP tool facade", [tools],
    values.verbose);
  console.log(LEGEND);
}

main();
