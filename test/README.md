# Tests

- `test_top.py`: runs all tests of the whole chip. They are in `top/`, and CI also runs them on the gate-level netlist
- `test_blocks.py`: runs all block tests
- `vectors.py`: all official Ascon vectors through the RTL, and the slower tests of `pd_ascon`
- `lib/`: what the tests share, see below
- `common/`: tests of shared blocks
- `randprix/`: TRNG block tests
- `paddock/`: crypto block tests

## Shared library

| File in `lib/` | Contents | Needs |
| --- | --- | --- |
| `trng_regs.py` | I2C address, registers and bits of the generator | Python only |
| `paddock_host.py` | The same for Paddock, and a driver for it | Python only, and a bus with `read` and `write` |
| `i2c_host.py` | Modelled I2C host that checks the timing of the bus | cocotb |
| `chip.py` | The whole chip with its two devices on the bus | cocotb |
| `racer_mock.py` | Gives `racer_model.v` the values of a mock ring | cocotb |
| `simulator.py` | Builds a design with Verilator and runs its tests | cocotb |
| `stream_check.py` | Checks that a waiting stream holds its data | cocotb |

To use them elsewhere, put `test/lib` on the Python path, and the top folder too for `model`. The first two also work on a computer that talks to a real chip.

## Running

From the top folder:

```sh
make test                                       # Everything but the gate-level test and the long SPICE runs
make test blocks
make test top                                   # One and two racers
make test top K="2-racers and ds_timing"        # One part
make test vectors
```

Each of these only starts pytest, which can also be called directly: `python -m pytest -n auto test/test_top.py`. Without `-n auto` the tests run one after another.

A new source file goes into `../info.yaml`, where the top-level test finds it.

All simulations run in Verilator, 5.036 or newer. Every cocotb test is one pytest test, and they run on all cores. Each design is built once. The builds stay in `sim_build/`, and only what changed is compiled again.

Verilator has no X. Registers start with random values instead, always the same ones for a test, so a test fails if the design depends on a register without reset. `lib/simulator.py` sets this up. It also lets the tests write only the inputs of the top module and the settings of the racers, because Verilator is several times slower if everything can be written.

For a gate-level run, build the chip with `make chip`, set `PDK_ROOT` to the folder that holds `ihp-sg13cmos5l`, and run `make test netlist`.

For a waveform of one test, run `WAVES=yes python -m pytest -s test/test_top.py -k "2-racers and ds_timing"`. It prints where `tb.fst` is written. Open it with `gtkwave` or `surfer`.
