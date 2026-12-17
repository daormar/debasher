// `vitest/config` re-exports Vite's defineConfig with the `test` option
// typed, so the same config file covers both `vite build` and `vitest`.
import { defineConfig } from 'vitest/config'
import type { Plugin } from 'vite'
import react from '@vitejs/plugin-react'
import { viteSingleFile } from 'vite-plugin-singlefile'

// Inlines all the JS and CSS into index.html and deletes their files from the
// bundle. Its step goes after those of Vite, since build.license (below)
// finds the packages of the page in the files that this plugin deletes.
const singleFile = viteSingleFile() as Plugin & { generateBundle: () => void }
const singleFileAtTheEnd: Plugin = {
  ...singleFile,
  generateBundle: { order: 'post', handler: singleFile.generateBundle },
}

// https://vite.dev/config/
export default defineConfig({
  // Inline all JS/CSS into index.html, a single file that the backend serves
  // without the token, as it holds none of the user's data.
  plugins: [react(), singleFileAtTheEnd],
  build: {
    // The licenses of the packages bundled in the page, which have to go
    // with every copy of it.
    license: { fileName: "third_party_licenses_web.md" },
  },
  server: {
    // Forward API calls to the FastAPI dev server so relative fetch("/api/...")
    // calls work under `npm run dev` too, not just in the same-origin production
    // build served by FastAPI's static mount. The requests keep their token
    // (Authorization) and their Host as they come: the proxy adds no token of
    // its own, which it would hand to anyone who reaches its port. Open
    // http://localhost:5173/#token=<the backend's DEBASHER_WEBUI_TOKEN> once.
    // WebSockets too, for the terminal of a session of Claude Code in the page.
    proxy: {
      "/api": { target: "http://localhost:8000", ws: true },
    },
    // The tests read files of the repository outside frontend/ (the sources
    // of the documentation that the Help menu links to); the dev server keeps
    // serving frontend/ only.
    ...(process.env.VITEST ? { fs: { allow: [".."] } } : {}),
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
  },
})
