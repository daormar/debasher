import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";

// The token file: where debasher_webui (api/serve.py) leaves the token of a
// backend for the MCP server to read by itself, named after its port, in the
// user's private runtime directory, with the PID of the backend and the time
// at which it started. The MCP server uses it only while that backend is
// alive, and only towards the local machine.

interface TokenFileContent {
  token: string;
  pid: number;
  started: string;
}

// Takes a port and the environment; returns the path of the token file of
// the backend on that port.
export function getTokenFilePath(port: string, env: NodeJS.ProcessEnv = process.env): string {
  const dir = env.XDG_RUNTIME_DIR
    ? join(env.XDG_RUNTIME_DIR, "debasher")
    : join(homedir(), ".debasher", "run");
  return join(dir, `webui-${port}.token`);
}

// Takes a URL; returns its port, or the default port of its scheme.
export function getUrlPort(url: URL): string {
  return url.port || (url.protocol === "https:" ? "443" : "80");
}

// Returns true when the host of a URL is localhost or a loopback address.
export function isLoopbackHost(hostname: string): boolean {
  return hostname === "localhost"
    || hostname === "[::1]"
    || /^127\.\d{1,3}\.\d{1,3}\.\d{1,3}$/.test(hostname);
}

// Takes a PID; returns when that process started, as `ps -o lstart=` prints
// it in the C locale and in UTC, as the backend recorded it, or an empty
// string when there is no such process.
export function readProcessStartTime(pid: number): string {
  try {
    return execFileSync("ps", ["-o", "lstart=", "-p", String(pid)], {
      env: { ...process.env, LC_ALL: "C", TZ: "UTC" },
      encoding: "utf8",
      stdio: ["ignore", "pipe", "ignore"],
    }).trim();
  } catch {
    return "";
  }
}

// Returns true when `pid` is a live process of the user: a signal 0 to the
// process of another user fails (EPERM), as to one that does not exist
// (ESRCH).
export function isOwnLiveProcess(pid: number): boolean {
  try {
    process.kill(pid, 0);
    return true;
  } catch {
    return false;
  }
}

// Takes the path of a token file; returns its content, or null when the file
// cannot be read or is not a token file.
function readTokenFile(path: string): TokenFileContent | null {
  try {
    const content = JSON.parse(readFileSync(path, "utf8"));
    return typeof content?.token === "string"
      && Number.isInteger(content.pid)
      && typeof content.started === "string"
      ? content
      : null;
  } catch {
    return null;
  }
}

export interface TokenFromFile {
  // The token to send, read at every request, since the backend may restart
  // with another one while the agent works.
  token: () => string | null;
  // Where the token comes from, for the error of a refused request.
  describe: () => string;
}

// Takes the URL of the backend and the environment; returns an object with two
// functions, not the token itself: `token`, the token source of the MCP server,
// which reads the token file of that port at each call and gives its token, or
// null (towards a host that is not a loopback one, or when its backend is not
// alive), and `describe`, which says where the token comes from, for the error
// of a refused request.
export function makeTokenFileSource(url: URL, env: NodeJS.ProcessEnv = process.env): TokenFromFile {
  const port = getUrlPort(url);
  const path = getTokenFilePath(port, env);

  if (!isLoopbackHost(url.hostname)) {
    return {
      token: () => null,
      describe: () =>
        `debasher_mcp sends the token only to a loopback address, such as 127.0.0.1, and ${url.hostname} is not one.`,
    };
  }

  // The start time of the process asked for the last content read, whose
  // comparison is the costly part of the check (it runs ps).
  let checked: { raw: string; started: string } | null = null;

  // Takes nothing; returns the token of the token file, or null.
  function token(): string | null {
    const content = readTokenFile(path);
    if (content === null || !isOwnLiveProcess(content.pid)) {
      return null;
    }
    // A token file with no start time could not tell its backend from a
    // process that took its PID, and neither could this side without ps.
    if (content.started === "") {
      return null;
    }
    const raw = JSON.stringify(content);
    if (checked?.raw !== raw) {
      checked = { raw, started: readProcessStartTime(content.pid) };
    }
    return checked.started === content.started ? content.token : null;
  }

  return {
    token,
    describe: () => token() === null
      ? `debasher_mcp found no token of a live backend in ${path}, which debasher_webui writes when it starts on this machine with port ${port}: is it running there?`
      : `debasher_mcp sent the token of ${path}, which the backend does not take: was the backend started by hand, with no token file?`,
  };
}
