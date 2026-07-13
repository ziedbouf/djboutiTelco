# =============================================================================
# CDR decoding toolkit
#
# Decodes Ericsson AIR (Account Information Request) CDR files with pycrate.
# Run `make` or `make help` to list the available commands.
# =============================================================================

# ---- configuration (override on the command line, e.g. `make decode FILE=x`) -
PYTHON ?= python
VENV   := .venv
# SRC: default input folder for batch decoding
SRC    ?= source
# DEST: output folder for decoded results
DEST   ?= destination
# FORMAT: json | text | csv | both | all
FORMAT ?= both
# PORT: port for the local CSV viewer web server
PORT   ?= 8000
SAMPLE := data/AIROUTPUTCDR_4007_6320_20260512-235715.AIR.gz
CCN_SAMPLE := source/CCNCDR44-04-Blk0Blk-4484-20260520214049-653-HACCN3_DJ

# venv interpreter differs between Windows and POSIX
ifeq ($(OS),Windows_NT)
  VENV_PY := $(VENV)/Scripts/python.exe
else
  VENV_PY := $(VENV)/bin/python
endif

# always drive pip through the interpreter (lets pip upgrade itself on Windows)
VENV_PIP := $(VENV_PY) -m pip

DECODE   := $(VENV_PY) src/cdr_decode.py
DECODECCN := $(VENV_PY) src/ccn_decode.py
CHECK    := $(VENV_PY) src/check_binary.py
SCAFFOLD := $(VENV_PY) src/scaffold_map.py
DUCKLOAD := $(VENV_PY) src/load_duckdb.py
DUCKQRY  := $(VENV_PY) src/duck_query.py
DUCKSRV  := $(VENV_PY) src/duck_server.py

.DEFAULT_GOAL := help

# -----------------------------------------------------------------------------
.PHONY: help
help: ## Show this help
	@echo "CDR decoding toolkit - available commands:"
	@echo ""
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}'
	@echo ""
	@echo "Examples:"
	@echo "  make install                 # create .venv and install deps"
	@echo "  make sample                  # decode the bundled AIR sample"
	@echo "  make decode FILE=data/x.AIR.gz"
	@echo "  make batch SRC=source        # decode every file in ./source"
	@echo "  make decode FILE=x DEST=out FORMAT=json"

# -----------------------------------------------------------------------------
.PHONY: venv
venv: $(VENV_PY) ## Create the local virtual environment (.venv)
$(VENV_PY):
	$(PYTHON) -m venv $(VENV)

.PHONY: install
install: venv ## Create .venv and install dependencies from requirements.txt
	$(VENV_PIP) install --upgrade pip
	$(VENV_PIP) install -r requirements.txt
	@echo "Environment ready. Try: make sample"

.PHONY: bootstrap
bootstrap: ## (Windows) Install prerequisites (git, python, make) via winget + set up .venv
	powershell -NoProfile -ExecutionPolicy Bypass -File scripts/bootstrap.ps1

.PHONY: doctor
doctor: ## Check that the required tools are installed and on PATH
	@echo "Checking required tools:"
	@git --version        || echo "  git:    MISSING  (run: make bootstrap)"
	@make --version | head -1 || echo "  make:   MISSING  (run: make bootstrap)"
	@$(PYTHON) --version  || echo "  python: MISSING  (run: make bootstrap)"
	@test -x "$(VENV_PY)" && echo "  venv:   OK ($(VENV_PY))" || echo "  venv:   MISSING  (run: make install)"

# -----------------------------------------------------------------------------
.PHONY: decode
decode: ## Decode a single file: make decode FILE=path/to/cdr.AIR[.gz]
ifndef FILE
	$(error FILE is not set. Usage: make decode FILE=data/your.AIR.gz [DEST=destination] [FORMAT=both])
endif
	$(DECODE) "$(FILE)" --out "$(DEST)" --format $(FORMAT)

.PHONY: batch
batch: ## Decode every file in a folder: make batch SRC=source [DEST=destination]
	$(DECODE) "$(SRC)" --out "$(DEST)" --format $(FORMAT)

.PHONY: sample
sample: ## Decode the bundled AIR sample from ./data into ./destination
	$(DECODE) "$(SAMPLE)" --out "$(DEST)" --format $(FORMAT)

# -----------------------------------------------------------------------------
.PHONY: ccn
ccn: ## Decode the bundled CCN sample (DRPL CDRCCN v4.4) into ./destination
	$(DECODECCN) "$(CCN_SAMPLE)" --out "$(DEST)" --format all

.PHONY: decode-ccn
decode-ccn: ## Decode a CCN file: make decode-ccn FILE=source/your.CCN
ifndef FILE
	$(error FILE is not set. Usage: make decode-ccn FILE=source/your.CCN [DEST=destination])
endif
	$(DECODECCN) "$(FILE)" --out "$(DEST)" --format all

# -----------------------------------------------------------------------------
.PHONY: check
check: ## Inspect a binary and recommend a decoding approach: make check FILE=...
ifndef FILE
	$(error FILE is not set. Usage: make check FILE=data/your.AIR.gz)
endif
	$(CHECK) "$(FILE)"

.PHONY: check-all
check-all: ## Run the smart checker over every file in SRC (default ./data)
	$(CHECK) $(wildcard $(SRC)/*) $(wildcard data/*)

.PHONY: map
map: ## Generate a field map from a sample: make map FILE=sample.CCN TYPE=ccn [FORCE=1]
ifndef FILE
	$(error FILE is not set. Usage: make map FILE=source/your.CCN TYPE=ccn)
endif
ifndef TYPE
	$(error TYPE is not set. Usage: make map FILE=source/your.CCN TYPE=ccn)
endif
	$(SCAFFOLD) "$(FILE)" --type "$(TYPE)" $(if $(FORCE),--force,)

.PHONY: viewer
viewer: ## Serve the web CSV viewer (http://localhost:PORT/viewer/, PORT default 8000)
	@echo "CSV viewer:  http://localhost:$(PORT)/viewer/"
	@echo "Auto-load a file: http://localhost:$(PORT)/viewer/?file=NAME.csv"
	@echo "(Ctrl-C to stop)"
	$(VENV_PY) -m http.server $(PORT)

# -----------------------------------------------------------------------------
.PHONY: duckdb
duckdb: ## Load decoded CSVs (from DEST) into destination/cdr.duckdb
	$(DUCKLOAD) --csv-dir "$(DEST)"

.PHONY: query
query: ## Run a SQL query: make query SQL="SELECT count(*) FROM air_a6 WHERE amount > 100"
ifndef SQL
	$(error SQL is not set. Usage: make query SQL="SELECT * FROM air LIMIT 10"  (or `make tables`))
endif
	$(DUCKQRY) --csv-dir "$(DEST)" "$(SQL)"

.PHONY: tables
tables: ## List the tables/views available to SQL queries
	$(DUCKQRY) --csv-dir "$(DEST)" --tables

.PHONY: sql
sql: ## Run a .sql query file: make sql FILE=queries/10_ccn_sessions.sql
ifndef FILE
	$(error FILE is not set. Usage: make sql FILE=queries/10_ccn_sessions.sql)
endif
	$(DUCKQRY) --csv-dir "$(DEST)" --file "$(FILE)"

.PHONY: duck
duck: ## Serve the DuckDB web SQL viewer (http://localhost:PORT/viewer/sql.html)
	$(DUCKSRV) --port $(PORT) --csv-dir "$(DEST)"

.PHONY: train
train: ## Serve the training portal + SQL editor (http://localhost:PORT/docs/)
	@echo "Training portal: http://localhost:$(PORT)/docs/index.html"
	@echo "SQL editor:      http://localhost:$(PORT)/viewer/sql.html"
	$(DUCKSRV) --port $(PORT) --csv-dir "$(DEST)"

# -----------------------------------------------------------------------------
.PHONY: clean
clean: ## Remove decoded output from the destination folder
	rm -rf "$(DEST)"/*.json "$(DEST)"/*.txt "$(DEST)"/*.csv "$(DEST)"/*.duckdb "$(DEST)"/*.duckdb.wal "$(DEST)"/ccn

.PHONY: clean-venv
clean-venv: ## Remove the virtual environment
	rm -rf $(VENV)

.PHONY: clean-all
clean-all: clean clean-venv ## Remove output and the virtual environment
