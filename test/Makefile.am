SUBDIRS = engine api sdk

EXTRA_DIST = utils/README.md utils/crap_report.py utils/bash_complexity.py \
utils/hotspots.py utils/coupling.py utils/module_depth.py \
utils/duplication.py utils/mutation.py utils/mutants.py \
utils/mutation_sandbox.py utils/mutation_pytest_plugin.py

# CRAP report (utils/crap_report.py) of the Python code of the API and of
# the engine. It is not part of `make check`: it is a report rather than a
# test, and it runs both Python suites again under coverage. It runs with the
# Python next to PYTEST, that of the virtual environment of the API, which
# also has coverage and radon once api/requirements-dev.txt is installed.
.PHONY: crap
if HAVE_PYTEST
crap:
	py=`dirname "$(PYTEST)"`/python; \
	test -x "$$py" || py="$(PYTHON)"; \
	"$$py" $(srcdir)/utils/crap_report.py $(top_srcdir)/api $(srcdir)/api && \
	echo && \
	"$$py" $(srcdir)/utils/crap_report.py $(top_srcdir)/engine $(srcdir)/engine
else
crap:
	@echo "pytest not found: skipping the CRAP report"
endif

# Complexity of the Bash functions of the engine (utils/bash_complexity.py),
# hotspots of the code (utils/hotspots.py), its change coupling
# (utils/coupling.py), the depth of its modules (utils/module_depth.py) and
# its duplication (utils/duplication.py): reports too, and static ones, so
# they need neither the tests nor the virtual environment of the API.
.PHONY: bash-complexity hotspots coupling module-depth duplication
bash-complexity:
	cd $(top_srcdir) && $(PYTHON) test/utils/bash_complexity.py

hotspots:
	cd $(top_srcdir) && $(PYTHON) test/utils/hotspots.py

coupling:
	cd $(top_srcdir) && $(PYTHON) test/utils/coupling.py

module-depth:
	cd $(top_srcdir) && $(PYTHON) test/utils/module_depth.py

duplication:
	cd $(top_srcdir) && $(PYTHON) test/utils/duplication.py

# Mutation report (utils/mutation.py) of the API and of the engine: the
# faults that the tests would not notice. It runs with the Python next to
# PYTEST, as the CRAP report does. MUTATION_ARGS passes it options and files:
# make mutation MUTATION_ARGS="--point api/topology.py"
.PHONY: mutation
if HAVE_PYTEST
mutation:
	py=`dirname "$(PYTEST)"`/python; \
	test -x "$$py" || py="$(PYTHON)"; \
	cd $(top_srcdir) && "$$py" test/utils/mutation.py $(MUTATION_ARGS)
else
mutation:
	@echo "pytest not found: skipping the mutation report"
endif
