import { apiFetch, hasToken, markTokenRefused, takeTokenFromAddress, unmarkTokenRefused } from "./apiFetch";
import { throwIfFailed } from "./backendRequests";

// What the web UI offers that depends on where the backend runs.
export interface WebuiInfo {
  // Whether the Help menu gives the command that starts Claude Code on a
  // program: not where the directories of the backend are not those of the
  // machine where Claude Code would run.
  claudeCode: boolean;
  // What that command is run through, to run it where the backend runs, as
  // the `docker compose exec` of the container of the Docker image; null to
  // run it as it is.
  claudeCodePrefix: string | null;
  // The command that installs Claude Code there, where it does not come with
  // the rest; null where the user installs it.
  claudeCodeInstall: string | null;
  // The URL of the backend from its own machine; null when the backend does
  // not know its port (uvicorn started by hand).
  backendUrl: string | null;
  // Whether the backend runs Claude Code in the page, in the terminal panel
  // of the editor: not where it is turned off, nor for a backend that the MCP
  // server of a session could not reach (it does not know its own URL, or the
  // MCP server would not send it the token), nor without debasher_claude.
  claudeCodeInPage: boolean;
}

// What a backend that cannot answer is taken to offer: the command as it is,
// naming the origin of the page, and no session in the page, which needs the
// backend.
export const DEFAULT_WEBUI_INFO: WebuiInfo = {
  claudeCode: true,
  claudeCodePrefix: null,
  claudeCodeInstall: null,
  backendUrl: null,
  claudeCodeInPage: false,
};

export async function getWebuiInfo(): Promise<WebuiInfo> {
  const response = await apiFetch("/api/webui/info");
  await throwIfFailed(response, `Failed to get what the web UI offers (${response.status})`);
  return response.json();
}

// Takes nothing; returns nothing, once the backend has answered or failed to.
// Asks the backend whether it takes the token of the tab, and takes away the
// mark that the token is refused only when the backend does take it.
export async function checkToken(): Promise<void> {
  try {
    // Any request would do, since they all carry the token: this one is cheap
    // and changes nothing, and its answer is not used.
    await getWebuiInfo();
    unmarkTokenRefused();
  } catch {
    // Refused again, or no answer, which tells nothing of the token: the mark
    // stays as it was
  }
}

// Takes nothing; returns nothing. Takes the token that the address of the page
// brings, when the page loads and whenever the address brings another one, and
// marks the token as refused when the page has none, which says how to get one
// before any request.
export function setUpPageToken(): void {
  takeTokenFromAddress();
  if (!hasToken()) {
    markTokenRefused();
  }
  // Opening the address with the token in a tab that is already open changes
  // only the fragment, which loads nothing again: the tab takes the token as it
  // is, unsaved changes included
  window.addEventListener("hashchange", () => {
    if (takeTokenFromAddress()) {
      checkToken();
    }
  });
}
