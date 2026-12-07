import { useCallback, useRef, useState } from "react";
import type { CSSProperties } from "react";

import { DOCS_LINKS, PROJECT_LINKS } from "../models/helpLinks";
import type { HelpLink } from "../models/helpLinks";
import CitationDialog from "./CitationDialog";
import ClaudeCodeDialog from "./ClaudeCodeDialog";
import { useClickOutside } from "./useClickOutside";
import { MENU_PANEL_STYLE } from "./menuStyles";

const ITEM_STYLE: CSSProperties = {
  textAlign: "left",
  padding: "8px 12px",
  border: "none",
  background: "none",
  cursor: "pointer",
  color: "inherit",
  font: "inherit",
  textDecoration: "none",
  whiteSpace: "nowrap",
};

const SEPARATOR_STYLE: CSSProperties = {
  borderTop: "1px solid #eee",
};

interface Props {
  // The home directory of the program, and whether it holds unsaved changes,
  // for the command that starts Claude Code on it.
  homeDir: string;
  unsavedChanges: boolean;
}

// Takes the home directory of the program and whether it holds unsaved
// changes, for the command of Claude Code; returns the Help menu of the
// toolbar: links to the documentation and to the project, each opened in a
// new tab so that the editor, and what it holds unsaved, stays as it is, the
// command that starts Claude Code on the program, and the reference of the
// article to cite.
export default function HelpMenu({ homeDir, unsavedChanges }: Props) {

  const [isOpen, setOpen] =
    useState(false);

  const [isCitationOpen, setCitationOpen] =
    useState(false);

  const [isClaudeCodeOpen, setClaudeCodeOpen] =
    useState(false);

  const containerRef =
    useRef<HTMLDivElement>(null);

  const closeMenu = useCallback(() => setOpen(false), []);

  useClickOutside(containerRef, isOpen, closeMenu);

  // Takes a link; returns its item of the menu, opened in a new tab without
  // access to the editor, which closes the menu
  function renderLink(link: HelpLink) {
    return (
      <a
        key={link.url}
        role="menuitem"
        href={link.url}
        target="_blank"
        rel="noopener noreferrer"
        onClick={closeMenu}
        style={ITEM_STYLE}
      >
        {link.label}
      </a>
    );
  }

  return (

    <div
      ref={containerRef}
      style={{
        position: "relative",
      }}
    >

      <button
        onClick={() => setOpen(open => !open)}
      >
        Help
      </button>

      {isOpen && (

        <div
          role="menu"
          style={{
            position: "absolute",
            top: "100%",
            // At the right end of the toolbar, the menu opens towards the
            // left so that it stays inside the window.
            right: 0,
            marginTop: 4,
            ...MENU_PANEL_STYLE,
            minWidth: 220,
          }}
        >

          {DOCS_LINKS.map(renderLink)}

          <div role="separator" style={SEPARATOR_STYLE} />

          <button
            role="menuitem"
            onClick={() => {
              closeMenu();
              setCitationOpen(true);
            }}
            style={ITEM_STYLE}
          >
            How to cite DeBasher...
          </button>

          {PROJECT_LINKS.map(renderLink)}

          <div role="separator" style={SEPARATOR_STYLE} />

          <button
            role="menuitem"
            onClick={() => {
              closeMenu();
              setClaudeCodeOpen(true);
            }}
            style={ITEM_STYLE}
          >
            Claude Code...
          </button>

        </div>

      )}

      {isClaudeCodeOpen && (
        <ClaudeCodeDialog
          homeDir={homeDir}
          unsavedChanges={unsavedChanges}
          onClose={() => setClaudeCodeOpen(false)}
        />
      )}

      {isCitationOpen && (
        <CitationDialog
          onClose={() => setCitationOpen(false)}
        />
      )}

    </div>

  );

}
