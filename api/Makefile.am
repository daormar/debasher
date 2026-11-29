apidir = $(pkgdatadir)/api
dist_api_DATA = __init__.py additional_methods_import.py			\
debasher_constants.py doc_mod.py file_inspection.py inherited_hooks.py main.py	\
markdown_parsing.py models.py node_reference.py node_relaunch.py option_handler_import.py paths.py	\
persistence.py program_import.py requirements.txt resident_generation.py	\
resident_fifos.py resident_import.py resident_node_code.py resident_supervisor_wiring.py	\
launch_record.py program_state.py run_guard.py saving.py script_generation.py	\
tool_sessions.py serve.py token_auth.py claude_sessions.py page_files.py	\
layout.py topology.py function_files_import.py process_names.py verbatim_source.py	\
option_handler_generation.py bash_text.py

routersdir = $(apidir)/routers
dist_routers_DATA = routers/__init__.py routers/execution.py		\
routers/fs_browse.py routers/processes.py routers/program_files.py	\
routers/programs.py routers/webui.py routers/claude.py

bin_SCRIPTS = debasher_webui

CLEANFILES = debasher_webui

EXTRA_DIST = .gitignore README.md debasher_webui.sh requirements-dev.txt

# Makefile: built again after a new configure, whose values it carries
debasher_webui: debasher_webui.sh Makefile
	rm -f $@
	echo "#! " $(BASH) > $@
	echo "debasher_pkgdatadir=\"$(pkgdatadir)\"" >> $@
	echo "debasher_bindir=\"$(bindir)\"" >> $@
	echo "debasher_libexecdir=\"$(libexecdir)\"" >> $@
	echo "debasher_pythondir=\"$(pythondir)\"" >> $@
	echo "debasher_default_python=\"$(PYTHON)\"" >> $@
	cat $< >> $@
	chmod ugo+x $@

clean-local:
	find . -name __pycache__ -type d -exec rm -rf {} + 2>/dev/null || true

dist-hook:
	rm -rf $(distdir)/.venv
	find $(distdir) -name __pycache__ -type d -exec rm -rf {} +
