EXTRA_DIST = conftest.py test_fs_browse.py test_paths.py test_doc_mod.py test_markdown_parsing.py test_program_import.py test_round_trip.py test_script_generation.py test_webui_programs.py \
test_resident_model.py test_resident_generation.py test_resident_import.py test_execution.py \
test_inherited_hooks.py test_node_reference.py test_resident_fifos.py test_digests.py test_environment_variables.py test_reachable_shared_dirs.py test_run_guard.py test_program_files.py test_webui_info.py test_token_auth.py test_serve.py test_debasher_webui.py test_claude_sessions.py test_claude_sessions_backend.py test_page_files.py test_topology.py \
test_process_names.py test_preamble_library.py test_persistence.py test_model_definitions.py test_process_inspection.py \
supervisor_wiring_case.json talk_candidates_case.json

if HAVE_PYTEST
check-local:
	$(PYTEST) $(srcdir)
else
check-local:
	@echo "pytest not found - skipping api unit tests"
endif
