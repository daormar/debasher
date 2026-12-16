import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import ProgramFilesPanel, { FILES_POLL_INTERVAL_MS, type OpenFileRequest } from "./ProgramFilesPanel";
import { ProgramProvider } from "../store/ProgramContext";
import { createEmptyProgram } from "../storage/programStorage";

// The editor of a file with a language, as a plain text area: jsdom does not
// lay out what CodeMirror draws
vi.mock("@uiw/react-codemirror", () => ({
  default: ({ value }: { value: string }) => <textarea aria-label="code" value={value} readOnly />,
}));

// A home directory holding one user file, `notes.txt`, which someone else
// may write (a new content and version) or delete (a null version).
interface Disk {
  content: string;
  version: string | null;
  // Whether the file has more lines than `content`.
  truncated?: boolean;
  // Whether the file has bytes that are not UTF-8.
  replaced?: boolean;
  // Whether the web UI writes the file, as it does the generated script.
  readonly?: boolean;
}

function backend(disk: Disk) {
  const writes: { content: string; expectedVersion?: string }[] = [];
  let name = "notes.txt";
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const body = init?.body ? JSON.parse(String(init.body)) : {};
    const tree = disk.version === null
      ? []
      : [{ name, path: name, type: "file", readonly: disk.readonly ?? false, children: null }];
    if (url === "/api/program-files/tree") {
      return new Response(JSON.stringify({ entries: tree }));
    }
    if (url === "/api/program-files/content") {
      return new Response(JSON.stringify(
        disk.version === null ? { kind: "missing" } : {
              kind: "file", content: disk.content, truncated: disk.truncated ?? false, replaced: disk.replaced ?? false, version: disk.version,
            }
      ));
    }
    if (url === "/api/program-files/version") {
      return new Response(JSON.stringify({ version: body.path === name ? disk.version : null }));
    }
    if (url === "/api/program-files/move") {
      name = body.dstPath;
      return new Response(JSON.stringify({ entries: [{ ...tree[0], name, path: name }] }));
    }
    if (url === "/api/program-files/write-content") {
      writes.push({ content: body.content, expectedVersion: body.expectedVersion });
      if (body.expectedVersion !== disk.version) {
        return new Response(JSON.stringify({
          detail: { code: "file-version", version: disk.version, message: "notes.txt changed on disk." },
        }), { status: 409 });
      }
      disk.content = body.content;
      disk.version = `${disk.version}+`;
      return new Response(JSON.stringify({ entries: tree, version: disk.version }));
    }
    throw new Error(`unexpected request to ${url}`);
  }));
  return writes;
}

async function poll() {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(FILES_POLL_INTERVAL_MS);
  });
}

async function openNotes() {
  render(
    <ProgramProvider initialProgram={{ ...createEmptyProgram("p"), homeDir: "/home/p" }}>
      <ProgramFilesPanel />
    </ProgramProvider>
  );
  await act(async () => {
    fireEvent.click(screen.getByText("Program files"));
  });
  await act(async () => {
    fireEvent.click(screen.getByText("notes.txt"));
  });
}

const buffer = () => document.querySelector("textarea") as HTMLTextAreaElement;

function type(text: string) {
  fireEvent.change(buffer(), { target: { value: text } });
}

describe("the program files panel and what someone else writes", () => {

  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    cleanup();
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("reads again in place a file that holds no unsaved change", async () => {
    const disk = { content: "v1", version: "1" };
    backend(disk);
    await openNotes();
    expect(buffer().value).toBe("v1");

    disk.content = "v2 from the agent";
    disk.version = "2";
    await poll();

    expect(buffer().value).toBe("v2 from the agent");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("asks before it loses unsaved changes, and saves them over what was written when the user chooses to", async () => {
    const disk = { content: "v1", version: "1" };
    const writes = backend(disk);
    await openNotes();
    type("mine");

    disk.content = "v2 from the agent";
    disk.version = "2";
    await poll();

    expect(screen.getByRole("alert")).toHaveTextContent(/written from elsewhere/);
    expect(buffer().value).toBe("mine");

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Save mine over it" }));
    });

    expect(writes.at(-1)).toEqual({ content: "mine", expectedVersion: "2" });
    expect(disk.content).toBe("mine");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("loads what was written, losing the unsaved changes, when the user chooses to", async () => {
    const disk = { content: "v1", version: "1" };
    backend(disk);
    await openNotes();
    type("mine");
    disk.content = "v2 from the agent";
    disk.version = "2";
    await poll();

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Load it (lose my changes)" }));
    });

    expect(buffer().value).toBe("v2 from the agent");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("asks when a save finds the file written since it was read, and writes nothing", async () => {
    const disk = { content: "v1", version: "1" };
    const writes = backend(disk);
    await openNotes();
    type("mine");
    disk.content = "v2 from the agent";
    disk.version = "2";

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Save" }));
    });

    expect(writes).toEqual([{ content: "mine", expectedVersion: "1" }]);
    expect(disk.content).toBe("v2 from the agent");
    expect(screen.getByRole("alert")).toHaveTextContent(/written from elsewhere/);
  });

  it("shows a file too long to read whole without letting the user edit it", async () => {
    backend({ content: "the beginning", version: "1", truncated: true });
    await openNotes();

    expect(screen.getByText("the beginning").tagName).toBe("PRE");
    expect(screen.getByTestId("uneditable-notice")).toHaveTextContent(/too long to edit here/);
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Rename" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Delete" })).toBeEnabled();
  });

  it("suggests no other editor for a long file that every save writes again", async () => {
    backend({ content: "the beginning", version: "1", truncated: true, readonly: true });
    await openNotes();

    expect(screen.getByTestId("uneditable-notice")).toHaveTextContent(/too long to show whole/);
    expect(screen.getByTestId("uneditable-notice")).not.toHaveTextContent(/another editor/);
  });

  it("shows a file that is not UTF-8 without letting the user edit it", async () => {
    backend({ content: "caf\uFFFD", version: "1", replaced: true });
    await openNotes();

    expect(screen.getByText("caf\uFFFD").tagName).toBe("PRE");
    expect(screen.getByTestId("uneditable-notice")).toHaveTextContent(/not UTF-8/);
  });

  it("saves a file with the line ends that it had", async () => {
    const writes = backend({ content: "a\r\nb\r\n", version: "1" });
    await openNotes();
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    type("a\nc\n");
    // An edit undone leaves nothing to save
    type("a\nb\n");
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    type("a\nc\n");

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Save" }));
    });

    expect(writes.at(-1)?.content).toBe("a\r\nc\r\n");
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  });

  it("goes on showing a renamed file, with what is unsaved of it", async () => {
    const writes = backend({ content: "v1", version: "1" });
    vi.stubGlobal("prompt", () => "renamed.txt");
    await openNotes();
    type("mine");

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Rename" }));
    });
    await poll();

    expect(screen.getByText("renamed.txt")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(buffer().value).toBe("mine");
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Save" }));
    });
    expect(writes.at(-1)).toEqual({ content: "mine", expectedVersion: "1" });
  });

  it("keeps a file that a poll does not find while it is being renamed", async () => {
    backend({ content: "v1", version: "1" });
    vi.stubGlobal("prompt", () => "renamed.txt");
    await openNotes();
    type("mine");
    const answer = globalThis.fetch;
    let finishMove = () => {};
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      const response = await answer(url, init);
      if (url === "/api/program-files/move") {
        await new Promise<void>(resolve => { finishMove = resolve; });
      }
      return response;
    }));

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Rename" }));
    });
    await poll();
    expect(screen.getByRole("alert")).toHaveTextContent(/deleted from elsewhere/);
    await act(async () => { finishMove(); });

    expect(screen.queryByRole("alert")).toBeNull();
    expect(buffer().value).toBe("mine");
  });

  it("says that hidden files go too before it deletes a directory, and not before a file", async () => {
    const asked: string[] = [];
    vi.stubGlobal("confirm", (question: string) => { asked.push(question); return false; });
    const directory = { name: "tools", path: "tools", type: "dir", readonly: false, children: [] };
    backend({ content: "v1", version: "1" });
    await openNotes();
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    cleanup();
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ entries: [directory] }))));
    render(
      <ProgramProvider initialProgram={{ ...createEmptyProgram("p"), homeDir: "/home/p" }}>
        <ProgramFilesPanel />
      </ProgramProvider>
    );
    await act(async () => {
      fireEvent.click(screen.getByText("Program files"));
    });
    fireEvent.click(screen.getByText(/tools/));
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));

    expect(asked[0]).toBe('Delete "notes.txt"? This cannot be undone.');
    expect(asked[1]).toMatch(/^Delete "tools" and everything in it, including any hidden files/);
  });

  it("offers only to load a file that someone else deleted", async () => {
    const disk: Disk = { content: "v1", version: "1" };
    backend(disk);
    await openNotes();
    type("mine");

    disk.version = null;
    await poll();

    expect(screen.getByRole("alert")).toHaveTextContent(/deleted from elsewhere/);
    expect(screen.queryByRole("button", { name: "Save mine over it" })).toBeNull();
  });

});

describe("the program files panel and a request to open a file", () => {

  // A home directory whose tree holds the test file only once `written`;
  // returns the URLs requested.
  function backendOfATest(state: { written: boolean }): string[] {
    const requests: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      requests.push(url);
      if (url === "/api/program-files/tree") {
        const children = [{ name: "test_count.py", path: "test/test_count.py", type: "file", readonly: false, children: null }];
        return new Response(JSON.stringify({
          entries: state.written ? [{ name: "test", path: "test", type: "dir", readonly: false, children }] : [],
        }));
      }
      if (url === "/api/program-files/content") {
        return new Response(JSON.stringify({ kind: "file", content: "def test_count(): ...", truncated: false, replaced: false, version: "1" }));
      }
      throw new Error(`unexpected request to ${url}`);
    }));
    return requests;
  }

  const panel = (openRequest: OpenFileRequest | null) => (
    <ProgramProvider initialProgram={{ ...createEmptyProgram("p"), homeDir: "/home/p" }}>
      <ProgramFilesPanel openRequest={openRequest} />
    </ProgramProvider>
  );

  const request = { path: "test/test_count.py", notice: "Created test/test_count.py: fill in its TODOs.", nonce: 1 };

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it("reads the tree at once and shows the file with its line, its directory expanded", async () => {
    const state = { written: false };
    const requests = backendOfATest(state);
    const { rerender } = render(panel(null));
    await act(async () => {
      fireEvent.click(screen.getByText("Program files"));
    });
    expect(screen.queryByText("test_count.py")).toBeNull();

    state.written = true;
    const treeReads = requests.filter(url => url.endsWith("/tree")).length;
    await act(async () => {
      rerender(panel(request));
    });

    expect(requests.filter(url => url.endsWith("/tree")).length).toBe(treeReads + 1);
    expect(screen.getByText("test_count.py")).toBeTruthy();
    expect(screen.getByText("Created test/test_count.py: fill in its TODOs.")).toBeTruthy();
    expect(buffer().value).toBe("def test_count(): ...");
  });

  it("opens a panel that is closed to show the file", async () => {
    backendOfATest({ written: true });
    const { rerender } = render(panel(null));
    await act(async () => undefined);

    await act(async () => {
      rerender(panel(request));
    });

    expect(buffer().value).toBe("def test_count(): ...");
  });

});
