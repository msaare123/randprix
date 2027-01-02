# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0

# Tests, all started with pytest from the Python environment of the README:
#
#   make test                               all of them
#   make test top                           one suite, or several
#   make test top K="3-racers and startup"    only the tests that K chooses
#   WAVES=yes make test top K=...       with waves, in test/out/waves; also for spice, in spice/.out/waves

# Verilator needs lz4 from Homebrew to write waves, and does not look there itself
ifeq ($(shell uname),Darwin)
export CPATH := /opt/homebrew/include
export LIBRARY_PATH := /opt/homebrew/lib
endif

PYTHON ?= python3
PYTEST = python -m pytest -v -n auto --dist worksteal $(if $(K),-k "$(K)")

# Python models
RUN_model = $(PYTEST)
# Each Verilog block, about two minutes
RUN_blocks = $(PYTEST) test/test_blocks.py --junitxml=test/out/results_blocks.xml
# Proofs of the control logic, a few seconds; needs yosys
RUN_formal = $(PYTEST) formal
# The whole chip with one to four racers
RUN_top = $(PYTEST) test/test_top.py --junitxml=test/out/results_top.xml
# Quick SPICE set, about a minute; run spice/setup.sh once before. Each file stays in
# one process, else several of them repeat the same simulations
RUN_spice = $(PYTEST) --dist loadfile spice/tests
ALL = model spice formal blocks top

# Not in `make test`, because of what they need or how long they take.
# The racer netlist against the simulated ring, a part of spice without ngspice
RUN_racer = $(PYTEST) spice/tests/test_netlist.py spice/tests/test_racer.py spice/tests/test_layout.py
# The tests of top on the netlist of `make chip`; needs PDK_ROOT
RUN_netlist = GATES=yes $(PYTEST) test/test_top.py --junitxml=test/out/results_netlist.xml
# Corners, mismatch, the tuning search and noise: simulations without pytest
RUN_spice-full = python -m spice.full corners mismatch tuning noise
# The same with the wires of macro/racer/layout, and how races end
RUN_spice-layout = python -m spice.full layout corners mismatch tuning noise ending
SUITES = $(ALL) racer netlist spice-full spice-layout

.PHONY: test lint fmt racer-gds chip ice40

# The words behind `make test` are suites, not targets. All of them run, also
# after a failure
ifeq ($(firstword $(MAKECMDGOALS)),test)
WORDS := $(filter-out test,$(MAKECMDGOALS))
UNKNOWN := $(filter-out all $(SUITES),$(WORDS))
ifneq ($(UNKNOWN),)
$(error no test suite "$(UNKNOWN)". There are: all $(SUITES))
endif
CHOSEN := $(filter-out all,$(WORDS))
ifneq ($(if $(WORDS),$(filter all,$(WORDS)),all),)
CHOSEN := $(ALL) $(filter-out $(ALL),$(CHOSEN))
endif

.PHONY: $(WORDS)
$(WORDS): test
	@:
endif

test:
	@failed=; $(foreach s,$(CHOSEN),echo "== $s"; $(RUN_$s) || failed="$$failed $s"; ) \
	if [ -n "$$failed" ]; then echo "FAILED:$$failed"; exit 1; fi

# Style and lint, then proof that every rule still rejects its bad example
lint:
	$(PYTHON) scripts/lint.py
	$(PYTHON) scripts/lint.py --examples
	$(PYTHON) scripts/config.py --check

# Rewrites whitespace only
fmt:
	$(PYTHON) scripts/fmt_rtl.py $$(find src macro -name "*.v")

# Layout of the racer macro, about a minute; needs Docker
racer-gds:
	macro/racer/build.sh

# The chip with the racer macros, a few minutes; needs Docker
chip:
	scripts/build_chip.sh

# Bitstream for the iCE40UP5K board of the Tiny Tapeout demo board, seconds; needs
# yosys, nextpnr-ice40 and icepack
ice40:
	$(PYTHON) scripts/build_ice40.py
