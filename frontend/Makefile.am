if INSTALL_FRONTEND

if BUILD_FRONTEND
FRONTEND_STAMP = .build-stamp
else
# No npm: frontend/dist/ is expected to already be present, vendored into
# this source tree by "make dist-vendored" (see the root Makefile.am and
# the dist-hook below). Nothing to build, so no stamp file to depend on.
FRONTEND_STAMP =
endif

if BUILD_FRONTEND
# npm runs under the node first in the PATH ("#!/usr/bin/env node"): put the
# directory of the node that configure found first, so that the build does
# not depend on the PATH of the shell that runs make.
NPM_ENV = PATH="$(NODE_BINDIR):$$PATH"

# Rebuild only when package.json, the lockfile, or source files change.
# The build makes both the frontend (dist/) and the MCP server
# (mcp/dist/debasher_mcp.mjs), which imports the program model of the
# frontend.
$(FRONTEND_STAMP): package.json package-lock.json vite.config.ts \
                    mcp/vite.config.ts \
                    $(shell find $(srcdir)/src $(srcdir)/mcp/src $(srcdir)/public -type f 2>/dev/null)
	$(NPM_ENV) $(NPM) ci
	$(NPM_ENV) $(NPM) run build
	touch $@

all-local: $(FRONTEND_STAMP)

check-local: $(FRONTEND_STAMP)
	$(NPM_ENV) $(NPM) run test

clean-local:
	rm -rf dist mcp/dist $(FRONTEND_STAMP)
endif

install-data-local: $(FRONTEND_STAMP)
	$(MKDIR_P) $(DESTDIR)$(pkgdatadir)/web
	cp -r dist/. $(DESTDIR)$(pkgdatadir)/web/
	$(MKDIR_P) $(DESTDIR)$(pkgdatadir)/mcp
	cp mcp/dist/debasher_mcp.mjs mcp/dist/third_party_licenses_mcp.md \
	   $(DESTDIR)$(pkgdatadir)/mcp/
	$(MKDIR_P) $(DESTDIR)$(pkgdatadir)/claude/plugin
	cp -r $(srcdir)/claude/plugin/. $(DESTDIR)$(pkgdatadir)/claude/plugin/

uninstall-local:
	rm -rf $(DESTDIR)$(pkgdatadir)/web $(DESTDIR)$(pkgdatadir)/mcp \
	       $(DESTDIR)$(pkgdatadir)/claude

# The launcher of the MCP server, which runs the module installed above
# under Node.js, and the one of Claude Code on a program, which gives it that
# server and the plugin installed above. Makefile: built again after a new
# configure, whose values they carry.
bin_SCRIPTS = debasher_mcp debasher_claude

CLEANFILES = debasher_mcp debasher_claude

debasher_mcp: mcp/debasher_mcp.sh Makefile
	rm -f $@
	echo "#! " $(BASH) > $@
	echo "debasher_pkgdatadir=\"$(pkgdatadir)\"" >> $@
	echo "debasher_node=\"$(NODE)\"" >> $@
	cat $(srcdir)/mcp/debasher_mcp.sh >> $@
	chmod ugo+x $@

debasher_claude: claude/debasher_claude.sh Makefile
	rm -f $@
	echo "#! " $(BASH) > $@
	echo "debasher_pkgdatadir=\"$(pkgdatadir)\"" >> $@
	echo "debasher_bindir=\"$(bindir)\"" >> $@
	cat $(srcdir)/claude/debasher_claude.sh >> $@
	chmod ugo+x $@

distclean-local:
	rm -rf node_modules

endif

EXTRA_DIST = src public scripts index.html package.json package-lock.json \
             vite.config.ts tsconfig.json tsconfig.app.json tsconfig.node.json \
             tsconfig.mcp.json mcp/src mcp/vite.config.ts mcp/debasher_mcp.sh \
             claude

# CRAP report of the frontend (scripts/crap_report.mjs), called by the
# `crap` target of the root Makefile. Like check-local, it runs where npm
# installed the dependencies of the frontend.
.PHONY: crap
if BUILD_FRONTEND
crap:
	test -d node_modules || $(NPM_ENV) $(NPM) ci
	$(NPM_ENV) $(NPM) run --silent crap
else
crap:
	@echo "npm not found: skipping the CRAP report of the frontend"
endif

# Depth of the modules of the frontend (scripts/module_depth.mjs), called by
# the `module-depth` target of the root Makefile after the reports of the
# engine and the API.
.PHONY: module-depth
if BUILD_FRONTEND
module-depth:
	test -d node_modules || $(NPM_ENV) $(NPM) ci
	$(NPM_ENV) $(NPM) run --silent module-depth
else
module-depth:
	@echo "npm not found: skipping the module depth report of the frontend"
endif

# "make dist" always ships pure sources (no dist/), matching autotools
# convention: a tarball you still need npm to build. "make dist-vendored"
# (see the root Makefile.am) sets DEBASHER_VENDOR_FRONTEND=yes to also
# embed an already-built frontend/dist/ in the tarball, so it can later be
# configured/installed without npm at all (configure.ac falls back to
# installing that prebuilt dist/ as-is when npm isn't found).
dist-hook:
	rm -rf $(distdir)/node_modules
	rm -rf $(distdir)/dist $(distdir)/mcp/dist
	if test "x$(DEBASHER_VENDOR_FRONTEND)" = "xyes"; then \
	  $(MKDIR_P) $(distdir)/dist $(distdir)/mcp/dist; \
	  cp -r dist/. $(distdir)/dist/; \
	  cp mcp/dist/debasher_mcp.mjs mcp/dist/third_party_licenses_mcp.md \
	     $(distdir)/mcp/dist/; \
	  : > $(distdir)/dist/.vendored; \
	fi
