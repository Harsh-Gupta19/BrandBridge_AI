# HPC Topic 7: containerised, reproducible training of the matching weights.
# Run from the repository root:  make -f hpc/t7/Makefile <target>
PY      ?= python3
VENV_PY ?= hpc/t8/.venv/bin/python     # pandas + matplotlib for the analysis
BACK_PY ?= backend/.venv/bin/python    # alembic for the drift guards

.PHONY: env train sweep concurrent builds analyze report drift down

env:          ## database container (restored from the dump) + reproducible slim image
	$(PY) hpc/t7/pipeline.py env

train:        ## one monitored, tracked training run (CPUS, MEMORY, REPEATS)
	$(PY) hpc/t7/pipeline.py train --cpus $(or $(CPUS),1) --memory $(or $(MEMORY),1g) \
	    --repeats $(or $(REPEATS),1) --tag $(or $(TAG),base)

sweep:        ## CPU limit 1/2/4 x 3 repeats, then a run with too little memory
	$(PY) hpc/t7/pipeline.py sweep

concurrent:   ## K = 1/2/4 jobs at once, 1 CPU each, 3 repeats
	$(PY) hpc/t7/pipeline.py concurrent

builds:       ## full vs slim image: size, cold/warm build time, identical IDs
	$(PY) hpc/t7/build_bench.py

analyze:      ## summary JSON + figures R1-R4
	$(VENV_PY) hpc/t7/analyze.py

report: analyze
	cd hpc/t8 && .venv/bin/python ../t7/build_report.py && \
	    node docx/render_docx.js ../t7/reports/report_content.json ../t7/reports/Topic7_Report.docx

drift:        ## one Alembic head, LF-only files (also in CI)
	$(BACK_PY) hpc/t7/check_drift.py

down:
	$(PY) hpc/t7/pipeline.py down
