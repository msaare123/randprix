# Randprix

A true random number generator chip for Tiny Tapeout TTIHP27a: IHP SG13CMOS5L, 2x2 tiles, 50 MHz. Two edge-racing ring oscillators make the randomness, and I2C is the only interface. Paddock, an Ascon crypto device, is a second I2C device on the same bus.

## Documents

All in `docs/`. Read the relevant section before working on a block.

| Document | Content |
| --- | --- |
| `design/architecture_randprix.md` | **Decides behaviour of the generator.** Blocks: "Top level", "Race control", "Self-calibration", "Health tests and output" |
| `datasheet.md` | For users of the chip: pins, sequences. **Decides the registers and commands of both devices.** Keep it in step with the RTL |
| `verilog-style.md` | Style rules and waivers |
| `design/racer-spice-results.md` | Ring numbers from SPICE |
| `design/architecture_paddock.md` | **Decides behaviour of Paddock**, and the layout settings it needs |

## Commands

Set up once: `brew install ngspice && spice/setup.sh` for SPICE, and `python3.11 -m venv .venv && .venv/bin/pip install -r test/requirements.txt`. Python 3.15 does not work with the pinned cocotb. All simulations need Verilator 5.036 or newer.

| Task | Command |
| --- | --- |
| Lint, before every commit | `make lint` |
| Lint one file | `python3 scripts/lint.py src/<file>.v` |
| Fix alignment | `make fmt` |
| All tests, but not the gate-level test and the long SPICE runs | `. .venv/bin/activate && make test` |
| Python model tests | `. .venv/bin/activate && make test model` |
| Quick SPICE set, 40 s | `. .venv/bin/activate && make test spice` |
| Full SPICE set, about 35 minutes | `. .venv/bin/activate && make test spice-full` |
| Racer netlist against the simulated ring | `. .venv/bin/activate && make test racer` |
| Full SPICE set with the wires of the finished racer, about an hour, before the final build | `. .venv/bin/activate && make test spice-layout` |
| Racer macro layout, needs Docker | `. .venv/bin/activate && make racer-gds` |
| Ring balance with the wires of `macro/racer/layout` | `. .venv/bin/activate && python -m spice.layout`, or with the path of another SPEF |
| Picture of the chip, after `make chip` and `make racer-gds` | `python3 scripts/draw_chip.py` |
| Block tests, about two minutes | `. .venv/bin/activate && make test blocks` |
| Formal proofs of the control logic, a few seconds, needs yosys | `. .venv/bin/activate && make test formal` |
| All official Ascon vectors and the slower tests of `pd_ascon` | `. .venv/bin/activate && make test vectors` |
| Top-level tests | `. .venv/bin/activate && make test top`, and `make test top K="2-racers and ds_timing"` for one part |
| Chip layout, about 5 minutes, needs Docker | `make chip` |
| Gate-level test of that chip, needs `PDK_ROOT` | `. .venv/bin/activate && make test netlist` |
| GDS, precheck, gate-level test in CI | GitHub Actions, `.github/workflows/gds.yaml` |

## Layout

- `src/config.json`: layout settings, made by `python3 scripts/config.py`. Never edit it: our settings are in `src/config_randprix.json`, the template of Tiny Tapeout in `src/config_tt.json`. `src/latches.sdc`: timing rules for the latches of Paddock
- `src/project.v`: top level. `src/common/`, `src/randprix/`, `src/paddock/`: one folder per core. Modules and files in `src/randprix/` start with `gp_`, for example `gp_stats`, and those in `src/paddock/` with `pd_`
- `macro/racer/`: the racer macro, with its finished layout in `layout/`. `make racer-gds` replaces that layout, and `make test racer` fails if a source has changed since. `layout_place.py` and `layout_route.py` make half B an exact copy of half A, turned by 180 degrees. `src/config_randprix.json` places it in the chip. `macro/power/`: the build step that runs the power stripes across the racers
- `model/`: Python models, with tests in `model/tests/`. `model/params.toml` holds all ring values and limits
  - `mock_ring.py` is a **mock ring**: it replaces the analog ring with realistic statistics
  - The other models, such as `stats.py`, are **bit-exact references** for the RTL block of the same name with `gp_` or `pd_` in front
- `spice/`: ring netlist and simulations. `wires.py` puts the wires of a finished layout into them. `spice/limits.toml` holds the pass limits, `spice/.tools/` the PDK and OpenVAF
- `test/top/`: whole chip, also run on the gate-level netlist. `test/common/`, `test/randprix/`, `test/paddock/`: block tests. `test/lib/`: what they share
  - `test/lib/simulator.py` builds with Verilator, which has no X: registers start with random values instead. `test/test_blocks.py` makes one pytest test of every cocotb test in `cocotb_<block>.py`, and `test/test_top.py` does the same for the chip, so new ones are found without a list. The targets of the `Makefile` only start pytest, which runs the tests on all cores. Tests can write only the inputs of the top module and the racer settings named in `simulator.py`
  - `trng_regs.py` holds the I2C address, registers and bits of the generator, `paddock_host.py` those of Paddock and its driver. Tests use these names, not numbers. `chip.py` is the whole chip on its bus, `i2c_host.py` a modelled I2C host.
  - `racer_model.v` replaces the racer macro, with values from `mock_ring.Racer`. `latch_model.v` replaces the latch, and stops the test if a latch input changes while it is open. `racer_quick.v` gives ready-made lap counts instead, for tests with many thousands of races
- `formal/`: proofs of `pd_core`, `gp_health_gate` and `gp_race_ctrl`. Its `README.md` says what is proven, and what to do when a proof fails
- `test/lint/`: a good and a bad example for each lint rule
- A new source file goes into `info.yaml`. The top-level test and `make chip` read the list there

Randprix and Paddock never use each other's modules. They meet only in the top level.

## Rules

- **If the architecture is unclear or wrong, stop and ask.** Then correct the document, not only the code.
- **Never weaken a test, limit or lint rule to make something pass.** Ask instead. A new waiver needs a reason that is true of the hardware.
- **Before calling a task done, run `make lint` and only the tests of what you changed,** for example `make test blocks K=stats`, plus the part of `make test top` it reaches. Do not run the full `make test`, `make chip` or `make racer-gds` unless asked: on every push CI builds the chip and runs all suites but SPICE. Say which checks were not run.
- **Never edit the ring cells, `gp_trim_dec` or `macro/racer/` without new SPICE checks.** Run `make test spice`, and `make test spice-full` and `make test spice-layout` before the final build. The stage order, select pin, dummy flip-flop and dummy inverter all matter, even where they look redundant.
- **The random bit is `laps[1]`, never `laps[0]`.** The lowest bit is biased, because the last lap is not always counted.
- **Python models come before RTL.** They are written from the architecture documents and the registers in the datasheet alone, and RTL is checked against them, never the other way round.
- **Write the test in the same task as the block,** and check that it fails on a broken block.
- **Build and test for `N_RACERS` 1 and 2.** No block may assume a fixed number.
- **Every cocotb test has a timeout,** so a hang fails fast: `@cocotb.test(timeout_time=..., timeout_unit=...)`.
- **Commit messages follow Conventional Commits:** `type(scope): description`, for example `fix(ci): repair the lint job`.
