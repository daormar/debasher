import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// The token of the page, from its address to the requests: each test loads the
// modules again, as a page that opens, since they keep the token and whether
// the backend refused it.
describe("the token of the page", () => {

  let listeners: Array<[string, EventListenerOrEventListenerObject]>;

  beforeEach(() => {
    vi.resetModules();
    window.localStorage.clear();
    listeners = [];
    const add = window.addEventListener.bind(window);
    vi.spyOn(window, "addEventListener").mockImplementation((type: string, listener: EventListenerOrEventListenerObject) => {
      listeners.push([type, listener]);
      add(type, listener);
    });
  });

  afterEach(() => {
    listeners.forEach(([type, listener]) => window.removeEventListener(type, listener));
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    window.history.replaceState(null, "", "/");
  });

  // Takes the fragment of the address; returns the modules of a page opened
  // there, its token set up.
  async function openPage(hash: string) {
    window.history.replaceState(null, "", `/${hash}`);
    const apiFetch = await import("./apiFetch");
    const { setUpPageToken } = await import("./webuiApi");
    setUpPageToken();
    return apiFetch;
  }

  // Takes the token that the backend knows; returns the tokens that the
  // requests bring from now on.
  function stubBackend(known: string) {
    const brought: Array<string | null> = [];
    vi.stubGlobal("fetch", vi.fn(async (_url: string, init?: RequestInit) => {
      const token = new Headers(init?.headers).get("Authorization")?.replace("Bearer ", "") ?? null;
      brought.push(token);
      return new Response("{}", { status: token === known ? 200 : 401 });
    }));
    return brought;
  }

  it("comes from the address, which keeps it no longer", async () => {
    const brought = stubBackend("abc");
    const { apiFetch, isTokenRefused } = await openPage("#token=abc");

    expect(isTokenRefused()).toBe(false);
    expect(window.location.hash).toBe("");
    await apiFetch("/api/webui/info");
    expect(brought).toEqual(["abc"]);
    // For a reload and for the other tabs
    expect(window.localStorage.length).toBe(1);
  });

  it("is missing in a page opened without it, which says so before any request", async () => {
    const brought = stubBackend("abc");
    const { isTokenRefused } = await openPage("");

    expect(isTokenRefused()).toBe(true);
    expect(brought).toEqual([]);
  });

  it("is taken from the address opened in the same tab, once the backend changed it", async () => {
    const brought = stubBackend("new");
    const { apiFetch, isTokenRefused } = await openPage("#token=old");
    await apiFetch("/api/webui/info");
    expect(isTokenRefused()).toBe(true);

    // The browser loads nothing again: it only tells the page
    window.location.hash = "#token=new";

    await vi.waitFor(() => expect(isTokenRefused()).toBe(false));
    expect(window.location.hash).toBe("");
    expect(brought).toEqual(["old", "new"]);
  });

  it("stays in the tab when the browser refuses to store it", async () => {
    const refuse = () => {
      throw new DOMException("The operation is insecure.", "SecurityError");
    };
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(refuse);
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(refuse);
    const brought = stubBackend("abc");

    const { apiFetch, isTokenRefused } = await openPage("#token=abc");

    expect(isTokenRefused()).toBe(false);
    expect(window.location.hash).toBe("");
    await apiFetch("/api/webui/info");
    expect(brought).toEqual(["abc"]);
  });

});
