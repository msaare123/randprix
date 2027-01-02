# Formal proofs

A cocotb test tries some cases. A proof here covers every input at every clock, for the rules where one missed clock would matter: the gate of the random bits, and the start of a race.

`make test formal` runs all proofs in a few seconds. It needs yosys, the Python environment, and nothing else. `python3 formal/prove.py` does the same without pytest, and can run a single one.

## What is proven

| Checker | Proven |
| --- | --- |
| `gp_health_gate_fv.v` | A closed gate gives no bits, and 61 equal bits in a row never leave. A gate that shows a failure is closed |
| `gp_trng_core_fv.v` | The verdict of a calibration only comes to a closed gate. `gp_health_gate_fv.v` assumes this. For 1 to 4 racers |
| `gp_race_ctrl_fv.v` | The lap counter is never cleared while the ring runs. The trim only changes while it stands still, and 8 clocks of rest come before each race |

## What is not

- **The rings.** `free_parts.v` replaces them with parts that can give any value.
- **Right results.** Whether the statistics and the tuner compute correctly is checked against the Python models.
- **Hangs.** The proofs show that nothing wrong happens, not that something happens at all.
- `i2c_slave` has no proof yet.

## How it works

Each checker is a top module around the unchanged RTL in `src/`. Its reset lasts for the first clock. The head of `prove.py` explains the names in a checker.

The solver shows that if everything holds in one clock, it holds in the next. It may start from states that the chip never reaches, so helpers (`h_`) describe the states it can. They are proven too, so a wrong helper cannot hide a problem.

When a proof fails, the message names the signals and shows the last clocks:

- **"goes wrong this soon after a reset"** is a real case.
- **"is not proven"** is either a bug, or a state that cannot be reached and needs another helper. After a change of the RTL, expect to update the helpers.

A property can also pass because it is always true. After writing a new one, break the RTL by hand once and check that the proof fails.
