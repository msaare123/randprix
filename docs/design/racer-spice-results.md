# Racer SPICE results

ngspice 47, OpenVAF-Reloaded 24.0.2 and IHP-Open-PDK e73adb4, with the IHP SG13CMOS5L models (PSP 103.8). Typical corner, 1.2 V, 27 °C unless stated. `make test spice`, `make test spice-full` and `make test spice-layout` repeat the main results.

## Conclusion

The three-NAND ring works, also with the wires of the finished macro. It is neutral at every corner, can be tuned with margin, ends races cleanly, and has enough simulated noise. What remains needs silicon.

## Ring under test

Per half: NAND, then 4 coarse, 3 medium and 8 choice stages of three NANDs each, and 8 inverters. Every trim stage follows an even number of inverters. The counter flop on `ak` is matched by an equal toggling flop on `bk`, and the winner inverter by an equal unused one. The netlist is made by `spice/ring.py`.

## Racer macro with its wires

Half B is half A turned by 180 degrees, cell by cell and wire by wire. The simulations use the extracted resistance, capacitance and coupling of all wires. Only the nominal wire corner was extracted.

In the chip only `winner` leads out of the macro. Its wire and two inputs were 9 to 48 fF in layouts of the chip, so every run below has 50 fF on `winner` and nothing on its dummy.

Drift in ps per lap, for one step of each trim:

| Condition | Lap time | Matched ring | Coarse | Medium |
| --- | --- | --- | --- | --- |
| tt | 3.98 ns | -3.3 | 26.0 | 5.7 |
| ss | 4.86 ns | -4.4 | 30.4 | 6.8 |
| ff | 3.27 ns | -1.8 | 22.9 | 5.7 |
| sf | 3.96 ns | -2.1 | 26.1 | 9.2 |
| fs | 4.01 ns | -4.0 | 26.2 | 2.7 |
| tt, -40 °C, 1.32 V | 3.18 ns | -2.8 | 20.4 | 4.3 |
| tt, 125 °C, 1.08 V | 5.07 ns | -2.9 | 34.6 | 9.9 |
| ff, -40 °C, 1.32 V | 2.66 ns | -1.7 | 18.5 | 4.4 |
| ss, 125 °C, 1.08 V | 6.37 ns | -4.2 | 42.2 | 12.1 |

- **Coarse step:** the tightest value, 18.5 ps against a limit of 18. More wire on `path_1` makes it larger (3.4 ps per fF), on `path_0` smaller (1.3 ps per fF). The coarse stages therefore have the two in changed places.
- **Mismatch, 100 racers:** sigma 21.3 ps, worst 52.7 ps. A new choice pattern moves the balance by 9.6 ps (1 sigma).
- **Tuning, 20 other racers:** all passed, after 2 to 23 measurements.

### Last-lap bias

Races were started just before their end, with a gap that grows in fine steps. The table shows by how many laps the range of odd counts is wider than that of even ones. The models assume 0.03. It biases `laps[0]`, but cancels in the random bit `laps[1]`.

| Condition | `ak` ends low | `ak` ends high |
| --- | --- | --- |
| tt | 0.035 | -0.002 |
| tt, -40 °C, 1.32 V | 0.032 | -0.006 |
| tt, 125 °C, 1.08 V | 0.014 | 0.007 |

### Noise

Slightly more than without the wires, and above the 0.5 ps that the lap limits assume:

| Condition | Thermal, per lap | Flicker, race to race |
| --- | --- | --- |
| tt | 1.34 ps | 0.18 ps |
| tt, -40 °C, 1.32 V | 0.94 ps | 0.12 ps |
| tt, 125 °C, 1.08 V | 2.26 ps | 0.26 ps |

### Why the layout is symmetric

A racer placed and routed automatically has an offset that depends on the wiring the router happens to choose, not on the size. Seven such layouts drifted by up to 15 ps at the typical corner and 31 ps at the slow extreme, from wire capacitance alone. That is inside the trim range, but uses part of it.

## Circuit level

These runs have no layout, and 1.5 fF per node as a guess for the wires.

Drift in ps per lap, for one step of each trim:

| Condition | Lap time | Matched ring | Coarse | Medium |
| --- | --- | --- | --- | --- |
| tt | 4.09 ns | 0.01 | 27.5 | 5.5 |
| ss | 5.00 ns | 0.00 | 32.2 | 6.6 |
| ff | 3.35 ns | 0.00 | 24.2 | 5.5 |
| sf | 4.07 ns | -0.03 | 27.7 | 9.1 |
| fs | 4.12 ns | 0.00 | 27.8 | 2.5 |
| tt, -40 °C, 1.32 V | 3.26 ns | 0.01 | 21.6 | 4.1 |
| tt, 125 °C, 1.08 V | 5.22 ns | -0.02 | 36.5 | 9.6 |
| ff, -40 °C, 1.32 V | 2.73 ns | 0.08 | 19.4 | 4.2 |
| ss, 125 °C, 1.08 V | 6.56 ns | -0.01 | 44.6 | 11.9 |

| Question | Result |
| --- | --- |
| Does the drift depend on the gap? | No, from half a lap down to about 400 ps |
| Mismatch, 100 racers | sigma 21.5 ps, worst 54.5 ps; trim range is more than ±110 ps |
| Effect of a new choice pattern | 10.1 ps (1 sigma) |
| Tuning, 20 other racers | All passed, after 1 to 38 measurements. The races were drawn with 0.5 ps of assumed noise |
| Complete races with ripple counter | 66, 66 and 311 laps; the counter agreed every time |
| Final level of `ak` | Opposite for opposite trim, so the winner is visible |

Coarse and medium steps have opposite signs when the same half is selected. `gp_trim_dec` therefore selects medium stages in the other half. The table gives the steps after this correction.

### How a race ends

The pulse shrinks at a constant rate until it is about 350 ps wide. Then the ring closes it faster and faster, within about ten laps. The last pulse can be too narrow for the counter to see. That only changes which lap counts as the last one.

Whether the counter sees it depends on its lowest bit. Narrowest pulse on `ak` that the first counter flip-flop accepts:

| Corner | Low pulse, bit 0 = 0 / 1 | High pulse, bit 0 = 0 / 1 |
| --- | --- | --- |
| Typical, 27 °C, 1.2 V | 110 / 117 ps | 103 / 83 ps |
| Slow, 125 °C, 1.08 V | 178 / 186 ps | 163 / 133 ps |
| Fast, −40 °C, 1.32 V | 73 / 75 ps | 68 / 62 ps |

This is why `laps[0]` is biased at any spread, and the random bit is `laps[1]`.

### Temperature and supply

11 tuned racers, trimmed at 27 °C and 1.2 V:

| Change | rms shift | Largest |
| --- | --- | --- |
| -20 °C | 1.3 ps | 2.8 ps |
| 85 °C | 0.8 ps | 1.4 ps |
| 1.14 V | 2.4 ps | 5.4 ps |
| 1.26 V | 1.7 ps | 3.8 ps |

The target window is 0.8 to 1.8 ps, so supply changes and larger temperature changes need a recalibration.

### Disturbance

| Case | Effect per lap |
| --- | --- |
| Own supply network, realistic (5 ohm, 2 nH, 5 pF) | up to 0.18 ps |
| Own supply network, poor (10 ohm, 5 nH, 2 pF) | up to 0.36 ps |
| Second racer on the same supply, six phases | below 0.12 ps after the first lap |
| Three other racers in step, on a shared supply network, realistic (5 ohm, 2 nH, 5 pF), six phases | below 0.06 ps after the first lap, up to 1.9 ps once in it |
| The same, poor (10 ohm, 5 nH, 2 pF) | below 0.23 ps after the first lap, up to 6.1 ps once in it |
| 5 fF extra on one node | about 5 ps |
| 20% random wiring differences on all nodes | sigma 6 ps |

### Loads on `ak` and `bk`

Shift of the balance, in ps per lap, from extra load on the two ring outputs:

| Case | Shift |
| --- | --- |
| Clock wire of the first counter flip-flop 5 fF heavier than the dummy's | 4.6 ps |
| Both clock wires 5 fF heavier | 0.01 ps |
| Unbuffered `winner` wire on `ak`, 10 fF | 9.2 ps |
| `winner` through an `inv_1` on `ak` only | 4.2 ps |
| The same with an equal unused `inv_1` on `bk` | 0.01 ps |
| 5 fF extra inside the flip-flop's own toggle loop | 0.02 ps, the same as the base ring |

### Noise from the transistor model

`python -m spice.full noise` takes the noise density of all 416 ring transistors from PSP at every moment of a quiet run, and injects random currents of that size. No current is chosen by hand.

| Condition | Thermal, per lap | Flicker, race to race |
| --- | --- | --- |
| tt | 1.31 ps | 0.18 ps |
| tt, -40 °C, 1.32 V | 0.87 ps | 0.12 ps |
| tt, 125 °C, 1.08 V | 2.11 ps | 0.26 ps |

- Thermal noise comes from 84 laps per condition (statistical error about 8%), flicker from 24 runs (about 15%).
- The method gives kT/C for a resistor and capacitor within 5%.
- Flicker is modelled as a new random constant for each transistor in each race. This is probably pessimistic.

## Rules for the ring

- **No muxes or paired tri-state inverters.** They make the ring push the edges apart by about 0.8% of the offset per lap, because switched-off transistors leave nodes floating. A three-NAND stage with the select on pin B does not.
- **All trim stages of one kind at the same parity.** At opposite parity they cancel.
- **Medium steps after every new choice pattern.** A random search without them fails on 2.5% of 20,000 modelled racers.

## Not covered

- Flicker noise on silicon. The runs above give an upper estimate, because switching transistors often have less.
- A complete race with noise, which is too slow to simulate. The growth of the gap noise with the square root of the number of laps was checked over 8 laps.
- Mismatch combined with process corners
