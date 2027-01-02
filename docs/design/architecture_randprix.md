# Randprix architecture: the generator

Randprix is a true random number generator for Tiny Tapeout TTIHP27a. Two self-calibrating edge-racing rings turn thermal noise into random bits, read over I2C.

This document decides the behaviour of the generator.

## Basis: the edge-racing paper

The entropy source follows K. Yang, D. Blaauw and D. Sylvester, [An All-Digital Edge Racing True Random Number Generator Robust Against PVT Variations](https://blaauw.engin.umich.edu/wp-content/uploads/sites/342/2017/11/YangAnAllDigitalEdge2016.pdf), IEEE Journal of Solid-State Circuits, vol. 51, no. 4, pp. 1022–1031, April 2016 (DOI 10.1109/JSSC.2016.2519383). The authors built it in 40 nm and 180 nm, so 130 nm sits between two processes where it worked.

| Aspect | Paper | This design |
| --- | --- | --- |
| Ring | 32 stages | 15 trim stages and 8 inverters per half, lap about 4 ns in SPICE |
| Adjustment | Each stage picks 1 of 8 identical inverters | 8 stages per half pick 1 of 2 identical NANDs, plus 4 coarse and 3 medium stages |
| Tuning control | Program on a host, random configurations | On-chip directed search, started by the software driver |
| Tuning criterion | Mean and maximum lap count | Lap spread (σ), average laps, winning edge and timeouts |
| Bits per race | 3 | 1, for margin |
| Racers | 1 | 2, XORed |
| Runtime check | Host watches collapse times | On-chip health and spread checks, read by the driver |

The new parts are therefore the on-chip spread measurement and the closed tuning loop. The racing principle itself is not new.

## Requirements

The design targets σ of at least 3 laps, and takes bit 1 of the lap count, laps[1], as the random bit. Its bias is about 10⁻⁵ at σ = 3 and below 10⁻¹² at σ = 5. The lowest bit is not used: the first counter flip-flop needs a different pulse width when it holds 0 than when it holds 1, so the last lap is not always counted. In nominal SPICE this biases the lowest bit by about 1.5% at any σ. Each value of laps[1] covers one odd and one even count, so the effect cancels.

Quality comes before speed. The design therefore uses 1 bit per race, XORs all healthy racers and keeps I2C as its only interface. A host that needs bulk random data expands the output with its own cryptographic generator.

| Item | Requirement |
| --- | --- |
| Shuttle | TTIHP27a, IHP SG13CMOS5L, 1.2 V core |
| Size | 2x2 tiles |
| Clock | 50 MHz |
| Output rate | At least 0.1 Mbit/s from the combiner on a typical chip, enough for I2C at 100 kHz. About 70 kbit/s on the slowest chips |
| Lap spread | σ ≥ 5 to accept a trim setting, close the gate below σ = 3 |
| Calibration time, once started by the driver | Under 300 ms for all three racers |
| Failure behaviour | No output unless at least one racer is healthy |
| Observability | Raw bits and full lap counts readable |

Out of scope: certified use for real keys, and cryptographic conditioning (hashing) of DATA. The host does the hashing.

## How a race works

Two signal edges chase each other around one ring until the faster one catches the other. The number of laps that takes is the random result.

### The racer in logic gates

![Both halves of the ring are the same chain of gates](drawings/racer-gates.svg)

```mermaid
flowchart LR
  S[start] --> NA[NAND A]
  NA -- edge 1 starts here --> HA["Half A: 8 inverters and 15 trim stages"]
  HA -- ak --> NB[NAND B]
  S --> NB
  NB -- edge 2 starts here --> HB["Half B: 8 inverters and 15 trim stages"]
  HB -- bk --> NA
  HB -- bk --> DF["Dummy flip-flop and dummy inverter, not used"]
  HA -- ak --> C["14-bit lap counter, laps[13:0]"]
  HA -- ak --> W["Small inverter: winner output"]
```

When `start` rises, both NAND outputs fall at the same moment. After the stop, `ak` shows the winner.

- **`start` = 0:** a NAND with a 0 on one input always outputs 1. Both chains settle and nothing moves.
- **`start` = 1:** a NAND with a 1 on one input works as an inverter. The loop then has an even number of inversions, so it can rest in either of two stable states. The two edges keep it busy until they meet.
- **After the stop:** `ak` rests at 0 or 1, which shows which edge won.

A normal ring oscillator has an odd number of inversions and never stops. The even number is what makes this ring stop, and the lap where it stops is the random result.

### One race, step by step

![Edge 1 gains on edge 2 until the two cancel](drawings/race-snapshots.svg)

| Moment | Gap between the edges |
| --- | --- |
| Start | 1000 ps, half a ring |
| After 250 laps | about 500 ps |
| After 450 laps | about 100 ps |
| After about 500 laps | 0: the edges cancel and the ring stops |

The numbers below use a simplified example: a 2 ns lap, 2 ps of mismatch and 0.35 ps of noise per lap. In SPICE the real ring has a lap of about 4 ns, so its gap starts at about 2000 ps, and more than 0.5 ps of noise.

1. **Clear.** `start` is 0, so both NAND outputs are 1 and the ring is still. The lap counter is 0.
2. **Start.** `start` goes to 1. Both NAND outputs fall at the same moment, which launches two edges half a ring apart. The gap between them is 1000 ps.
3. **Race.** Both edges run around the ring, and the counter adds 1 per lap. Edge 1 is slightly faster because of mismatch, so the gap shrinks by about 2 ps each lap.
4. **Noise adds up.** Thermal noise moves the gap by about 0.35 ps per lap in either direction. After 500 laps these small steps add up to about 8 ps, which is worth 4 laps.
5. **Catch.** Edge 1 reaches edge 2. The pulse between them disappears, both edges are gone, and the ring settles. Which edge won is visible in the final state.
6. **Read.** `gp_stop_det` sees the same count four times in a row. Bit 1 of the count, laps[1], is the random bit: 507 laps gives 1, and 504 gives 0.
7. **Repeat.** The ring is cleared and the next race starts from the same state. The whole cycle takes about 1.3 µs in this example.

Five simulated races with 2 ps mismatch and 0.35 ps noise per lap, chosen to show different endings:

![Noise alone moves the finish by several laps](drawings/race-endings.svg)

| Race | Lap where the ring stops | Random bit |
| --- | --- | --- |
| 1 | 502 | 1 |
| 2 | 504 | 0 |
| 3 | 496 | 0 |
| 4 | 507 | 1 |
| 5 | 499 | 1 |

Nobody can predict whether the bit will be 0 or 1, because the noise shifts the end by several laps. That is why the spread σ matters. If the edges were badly matched, the race would end after a few laps, before noise could move the result, and the bit would always be the same.

Trim makes the edges nearly equal, so that races are long enough. It adds no randomness itself.

## Top level

Each racer is an independent channel that races continuously and hands over one result per race. Once it is healthy, its health gate sends random bits on an AXI-Stream. The combiner XORs the streams. Up to 16 bytes wait for I2C, and what comes while there is no room is dropped.

```mermaid
flowchart TB
  subgraph CH["gp_racer_ch x N_RACERS"]
    direction LR
    RC["gp_race_ctrl: start, timeout"] --> R["racer: ring, trim, lap counter"]
    R --> SD["gp_stop_det: laps and winner into clk domain"]
    SD --> RS["gp_race_ctrl: result, held until taken"]
    RS -- result --> HG["gp_health_gate: tests every bit"]
  end
  HG -- AXI-Stream --> CO["gp_combiner: XOR of all open channels"]
  CO -- AXI-Stream --> SR["gp_shift_reg: valid after 8 new bits"]
  SR -- bits without room --> X[dropped]
  SR -- bytes --> BF["gp_byte_fifo: 16 bytes"]
  R -- lap 512 --> LT["gp_lap_timer: selected racer"]
  LT --> I2C
  RS -- result --> ST["gp_stats: spread, average, wins, timeouts"]
  ST --> TU["gp_tuner: one racer at a time"]
  CC["gp_cal_ctrl: which racer, and when"] --> TU
  TU -- trim --> R
  BF --> I2C["gp_i2c_regs: data, status, settings"]
  I2C -- calibrate --> CC
  I2C -- manual trim --> R
  I2C <--> BUS["SCL uio[2], SDA uio[1], IRQ uio[0]"]
```

The racer is a hardened macro, laid out once and placed once per channel. Every other block is ordinary synchronous Verilog on `clk`.

The top module is `tt_um_msaare123_randprix`. SDA is open drain: the output value is always 0, and only the output enable switches. Debug pins stay low in RUN mode, so random bits never leak. The I2C address is `{5'b01010, ui_in[1:0]}`.

| Pin | Function |
| --- | --- |
| `ui_in[1:0]` | I2C address, low bits |
| `ui_in[2]` | Inhibit: stops all rings and holds race control, stats and tuner, so it causes no timeouts or failures. Synchronised to clk; the interrupted race is discarded |
| `uio[1]`, `uio[2]` | SDA, SCL, external pull-ups. On the demo board they reach a hardware I2C pair of the RP2350. The [recommended positions](https://tinytapeout.com/specs/pinouts/), `uio[3]` and `uio[2]`, do not |
| `uo_out[3:0]` | Lap clock / 256 of each racer, debug modes only |
| `uo_out[4]`, `uo_out[5]` | Ready, alarm |
| `uo_out[6]`, `uo_out[7]` | Raw bit, raw valid, debug modes only |
| `uio[0]` | IRQ to the host: open drain, active low, external pull-up |

## Stream interface

The blocks are connected with valid/ready handshakes on `clk`. No block needs to know how another one works inside. No block hands over data, results or trim codes with a bare pulse: everything waits until it is taken. Only the racer itself is controlled directly, with `start` and `clr`.

| Handshake | From, to | Fields |
| --- | --- | --- |
| Race result | Channel to health gate and `gp_stats` | `laps`, `winner`, `timeout` |
| Trim code | Tuner or I2C to channel | `coarse`, `medium`, `choice` |
| Calibration request | I2C to tuner | `racers`, `full` |
| Random bits | Health gate to combiner to shift register | AXI-Stream, below |
| Random byte | Shift register to buffer to I2C | AXI-Stream with 8-bit `tdata` |
| Register bytes | `i2c_slave` to and from `gp_i2c_regs` | AXI-Stream with 8-bit `tdata` |

The first four have one port per field, such as `m_laps`, with `m_valid` and `m_ready`. A calibration request is taken in the same clock, so it has no `m_ready`. The receiver has the same names with `s_`. They follow the AXI-Stream handshake rules but are not AXI-Stream, so their names have no `_axis_`. The random bits use this stream:

| Signal | Width | Meaning |
| --- | --- | --- |
| `tvalid` | 1 | A bit is available |
| `tready` | 1 | The receiver takes it |
| `tdata` | 1 | The random bit |

The 1-bit `tdata` is a deliberate departure from the AXI-Stream standard, which uses whole bytes. The handshake rules are unchanged. Connecting a standard AXI-Stream block would need a small adapter that pads the bit to a byte.

1. **Channel:** sends one result per race, also after a timeout. The next race starts only when the result has been taken. The health gate and, when it listens to this racer, `gp_stats` both get every result: it counts as taken when both have it.
2. **Health gate:** takes laps[1] of each result as the random bit. A timeout gives no bit. It passes a bit only if the channel is tuned and the health tests are clean. While the gate is closed, the channel keeps racing for tuning and tests, but sends nothing.
3. **Combiner:** waits for one bit from every open channel and XORs them. A channel that closes leaves the set at once, and any bit it still offers is taken and discarded.
4. **Output shift register:** holds the 8 newest bits and never makes the stream wait, so it has no `tready`. Every new bit goes in and pushes out the oldest one, whether or not anyone reads. The buffer takes the whole byte at once.
5. **Output buffer:** keeps up to 16 bytes in order. While it is full it takes no more, so the shift register drops bits again.

AXI-Stream does not allow a sender to withdraw a bit once `tvalid` is high. Dropping therefore happens only in the receiver.

Two bytes are exceptions to the rule that offered data stays the same. Until the buffer takes it, the byte of the shift register is always the newest 8 bits, and a register byte is always the present value.

A `valid` flag tells whether the register may be read:

- It is set when 8 new bits have been shifted in.
- It clears when I2C takes the byte, and the count starts again from 0. The register keeps filling while I2C sends that byte.
- An alarm in RUN or a mode change clears the flag and restarts the count. RAW and LAP work during an alarm.

A byte that is already being sent is finished even then. The oldest bit goes first, as the top bit of the byte.

Every valid byte therefore holds 8 bits that have never been sent before.

## Parameters

The design scales with build-time parameters, kept in one shared file. The chip has three racers in 2x2 tiles.

| Parameter | Default | Allowed | Effect |
| --- | --- | --- | --- |
| `N_RACERS` | 3 | 1–4 | Racers, each with its own stop detection and health tests |
| `MIN_USABLE` | 1 | 1 to `N_RACERS` | Healthy racers needed for output; must be 1 with a single racer |
| `N_COARSE` | 4 | 3 or 4 | Coarse stages per ring half |
| `K_INV` | 8 | Even | Plain inverters per ring half, sets the lap time |
| Accept, warning and fail limits | See Self-calibration |  | Fixed in hardware. MINLAPS can only choose stricter ones |

The lap counter of the racer has 14 bits. They hold the longest race: timeout divided by the fastest lap time. A build with an invalid combination must stop with an error.

Rules for scaling:

- Per-racer blocks are generated from `N_RACERS`. No block may assume a fixed number.
- The register map stays the same in every build. Bits and trim registers of missing racers read 0 and ignore writes.
- Software reads the CONFIG register to learn what was built.
- With `N_RACERS` equal to `MIN_USABLE`, output pauses while a racer is calibrated. More racers than the minimum avoid this.
- The racer macro is identical in every build, so its layout and SPICE results stay valid.

## Racer macro

Mismatch closes the gap between the edges steadily, and noise moves it randomly. When one edge catches the other, the ring stops and the lap count is the result.

The ring is the one drawn in "The racer in logic gates". Each half has 4 coarse, 3 medium and 8 choice stages, 8 inverters and its own trim bits. Both halves have the same layout. `bk` carries a dummy flip-flop to match the counter on `ak`.

The two edges have opposite polarity at every node. Trim therefore works only if it changes rising and falling delay by different amounts. Slowing a stage equally for both does nothing to the race.

### Trim stages in logic gates

Each half has three kinds of trim stage, spread between its inverters. All of them are built from three NAND gates:

![Each trim stage picks one of two NAND gates](drawings/trim-stages.svg)

Logic of every trim stage: `out = ~(~(in & ~sel) & ~(in & sel))`, which equals `in`.

| Stage | Path for sel = 0 | Path for sel = 1 | Difference |
| --- | --- | --- | --- |
| Coarse | 2-input NAND | 3-input NAND | 28 ps |
| Medium | Small NAND | Larger NAND | 5 ps |
| Choice | Equal NAND | Equal NAND | Random, from manufacturing |

One of the first two NANDs passes the edge, and the other is held at 1. Both paths do the same logic. They differ only in how long a rising or falling edge takes to pass, and that difference is the trim.

### Rules for the ring cells

SPICE showed that these rules decide whether the ring works well:

1. **No muxes or switched-off tri-state gates in the ring.** Their floating internal nodes remember the previous edge. A ring with them pushes the edges further apart by about 0.8% of the offset every lap, which makes tuning about three times harder. The three-NAND stage does not do this.
2. **The select signal goes to pin B of `nand2_1`, the lower transistor.** With the select on pin A, the effect comes back.
3. **All trim stages of one kind need the same parity of inversions before them.** Stages at opposite parity work against each other and cancel. The stage order is `ORDER` in `spice/ring.py`.
4. **`bk` carries a dummy flip-flop equal to the first counter flip-flop on `ak`.** It must also toggle in the same way. Without it the balance shifts by about 2 ps per lap. The winner output is matched too: it leaves ak through one small inverter, and bk drives an identical unused one. An inverter on ak alone shifts the balance by about 4 ps per lap. Both inverters should also drive equal loads, but in the chip only `winner` leads out of the macro. That shifts the balance by 2 to 5 ps per lap for 10 to 50 fF, which the trim absorbs.

### Ring size

A lap takes about 4 ns in SPICE at the typical corner. `K_INV` changes the lap time if needed. Only bit 0 of the ripple counter runs at that speed.

### Structure and interface

Each half has 15 trim stages and 8 inverters. A trim stage inverts twice, so only the inverters count for parity. Their number must be even, so that the ring rests in a stable state when `start` is 0.

| Stage type | Per half | Selects between | Effect per stage, SPICE |
| --- | --- | --- | --- |
| Coarse | 4 | `nand2_1` or `nand3_1` | 28 ps per lap |
| Medium | 3 | `nand2_1` or `nand2_2` | 5 ps per lap |
| Choice | 8 | Two identical `nand2_1` | Random; a new 16-bit pattern moves the offset by about 10 ps (1 sigma) |
| Inverter | 8 | Fixed `inv_1` | None |

The third NAND of every trim stage is a `nand2_1` that joins the two paths.

| Signal | Width | Direction | Meaning |
| --- | --- | --- | --- |
| `start` | 1 | In | 0 = cleared, 1 = race |
| `clr` | 1 | In | Clears the lap counter |
| `sel` | 30 | In | Select bits, 15 per half |
| `laps` | 14 | Out | Lap count, valid once stopped |
| `winner` | 1 | Out | Inverse of the final level of `ak`: which edge caught the other |
| `mon` | 1 | Out | Lap clock / 256 |

The lap counter is a ripple counter on `ak`, which has one rising edge per lap.

### Trim

Trim has three groups, from large steps to small ones. A stage changes the race only through the difference between its rise and fall delay, so the same setting in both halves cancels out.

- **Coarse, −4 to 4:** 28 ps per lap each, ±110 ps in total.
- **Medium, −3 to 3:** 5 ps per lap each. Together with choice they cover the space between coarse steps.
- **Choice, 16 bits:** each bit picks one of two equal NANDs. Their manufacturing differences give 65,536 settings with small, unpredictable offsets. This is the paper’s method.

The range is sufficient. In 100 simulated racers with the wires of the macro, the offset had a sigma of 21 ps and a worst case of 53 ps, so the range is about 5 sigma. The search under Self-calibration tuned all of 20 other racers in SPICE.

An extra 1 fF of wiring on one node of one half moves the balance by about 1 ps per lap. Random wiring differences of 20% on every node add a sigma of 6 ps. The two halves of the macro therefore have the same wires, see "Special handling for the rings".

A positive code always widens the gap between the edges. A positive coarse code selects that many stages in half A and a negative one in half B. Medium is the other way round, because in SPICE its larger NAND has the opposite effect to the 3-input NAND of a coarse stage: selecting one coarse stage in half A gives +27.6 ps per lap, and one medium stage −5.5 ps. Choice bits [7:0] belong to half A and [15:8] to half B. In `sel`, each half has coarse in [3:0], medium in [6:4] and choice in [14:7], with half A in the low 15 bits.

### How well it must match

```latex
\sigma \approx s\,\frac{\sqrt{1730/m}}{m}
```

Here s is noise and m is mismatch, both in ps per lap. The gap starts at about 2030 ps, and the last 300 ps close by themselves, which leaves 1730 ps.

SPICE runs with the noise of the transistor model and the wires of the macro give 0.9 to 2.3 ps of thermal noise, and 0.12 to 0.26 ps of flicker noise from race to race. The table and the limits use s = 0.5 ps, to stay on the safe side. Flicker noise is not included in the table. It adds even more spread from race to race, but it changes slowly, so the design does not count on it.

| Mismatch m | Average laps | Race time | Spread σ (s = 0.5 ps) | Verdict |
| --- | --- | --- | --- | --- |
| 5 ps | 350 | 1.4 µs | 1.9 | Too small |
| 2.5 ps | 681 | 2.8 µs | 5.1 | Fail limit |
| 2.3 ps | 754 | 3.1 µs | 6 | Warning limit |
| 1.8 ps | 960 | 3.9 µs | 8.6 | Accept limit |
| 1.5 ps | 1150 | 4.7 µs | 11 | Good |
| 0.8 ps | 2200 | 8.9 µs | 29 | Longest race accepted |
| 0.4 ps | 4300 | 17.6 µs | 82 | Times out |

The trim must land between 0.8 and 1.8 ps of mismatch on a typical chip, on either side of zero. The upper edge guarantees the spread. The lower edge keeps races under 9 µs, so that I2C at 100 kHz still gets a bit every 10 µs.

### Temperature, supply and the end of a race

The numbers are in the [SPICE results](racer-spice-results.md). They show four things that the design depends on:

- **The untuned ring is neutral** at every process corner, from −40 to 125 °C and from 1.08 to 1.32 V.
- **A tuned racer drifts,** because its own mismatch changes a little with temperature and supply. A product therefore needs a regulated supply, and must recalibrate after temperature changes of about 20 °C. The spread check catches a racer that has drifted too far.
- **Every race ends cleanly,** and the ripple counter and `winner` are then right. Only whether the very last lap is counted can depend on bit 0 of the count.
- **Racers hardly disturb each other through the supply.** No stable spacing was found that could keep the edges apart.

## Racer for the iCE40UP5K

`macro/racer_ice40/racer.v` replaces the macro on the iCE40UP5K board for the Tiny Tapeout demo board. It has the same ports, and every other block is unchanged. It is for trying the design, not for real keys, and has not run on hardware yet.

An FPGA has no gates of different sizes, and the rise and fall delays of a LUT differ by only 10 to 35 ps from pin to pin. So the ring signal enters each LUT twice, on a slow and on a faster pin. The AND of the two delays only rising edges, the OR only falling ones, and `sel` swaps them. The direction of every step therefore follows from the logic, and only its size from the chip.

| | iCE40UP5K, published typical delays | Macro |
| --- | --- | --- |
| Lap | about 57 ns | 4 ns |
| Coarse step, pins I0 and I3 | 516 ps | 28 ps |
| Medium step, pins I0 and I2 | 95 ps | 5 ps |
| One choice bit, pins I0 and I1 | 78 ps, plus what manufacturing adds | about 3 ps, random |

- **Clock:** 4 MHz. The steps have about the same size in relation to the lap as in the macro, so the tuner and its limits fit. But at 12 MHz or more, races longer than the accept limit run into the timeout.
- **I2C:** at most 50 kHz, because the bus filter and hold time count clocks.
- **Ring:** a NAND and 15 trim stages per half, without inverters. No stage inverts, so all steps of a kind add up.
- **Placement:** each half fills two logic tiles, and half B is half A turned by 180 degrees. The build fails if the wires of the two halves differ in delay.
- **Counter:** only bit 0 runs on `ak`. The others count together when it falls.

In the race model, with 200 ps of assumed offset and 15 ps of noise per lap, the search tuned over 99% of 300 racers at 4 MHz and none at 12 MHz. Offset and noise are guesses until a board has been measured in LAP mode.

## Race control

Every channel has its own state machine, so racers run independently and at their own speed. A timeout guarantees that a perfectly matched ring cannot hang its channel.

```mermaid
stateDiagram-v2
  [*] --> CLEAR
  CLEAR --> RACE: cleared
  RACE --> RESULT: stopped
  RACE --> RESULT: timeout
  RESULT --> CLEAR: result taken
```

A race that times out gives no bit and is counted.

- **CLEAR:** hold `start` low for 8 clocks and the counter clear for the first 4. Wait here while the racers are stopped by the mode or by inhibit.
- **RACE:** raise `start`. Leave when the ring has stopped or the timeout expires (800 clocks, or 16 µs, by default).
- **RESULT:** offer the lap count, winner and timeout flag until they are taken. The stopped ring is left alone meanwhile, because its counter holds the lap count. After a timeout the ring is stopped at once, and lap count and winner are sent as 0. A result on offer is never withdrawn, not even by inhibit.

`rst_n` clears `start` asynchronously, so no ring can run before the clock is present or while the design is held in reset.

### Detecting the stop

The lap counter is asynchronous to `clk`, and its bits change one after another. A single sample can therefore show a count that never was. When a whole number of laps fits in a clock, for example 8 laps of 2.5 ns, wrong samples can even repeat.

`gp_stop_det` compares only the lowest 5 bits. The ring has stopped when **four samples in a row are equal** and all of them were taken during the race. In the Python model `stop_det.py`, a running counter never passes this test in 1.2 million races, most of them at the critical lap times. With 4 bits, or with three samples, it sometimes does.

After that, the racer's own counter and `winner` hold still, so the result is read straight from them. No copy is needed. `gp_race_ctrl` lets the count through only while a result waits, so the running count does not switch any logic.

The 14-bit counter holds 16,383 laps, enough for the 16 µs timeout even at 1.2 ns per lap.

### Speed

The slowest open channel sets the combined rate, because the combiner needs a bit from each. An accepted racer gives a bit every 4 to 9 µs. I2C at 100 kHz takes 90 µs per byte and uses one bit every 10 µs, so the shift register refills in time and long reads run at line speed, about 11 kB/s. Slow races, or a run of timeouts, can still leave a byte invalid, so the host checks underflow after each block. The tuner treats repeated timeouts as a fault.

## Self-calibration

In a product, tuning is automatic: LOCK starts the first calibration, and `AUTO_CAL` repairs a racer that fails later. For testing, the driver starts calibrations itself or tunes by hand in manual mode. No factory calibration is needed.

```mermaid
flowchart TB
  A["CAL or AUTO_CAL starts, gate closes"] --> B[Measure 256 races]
  B --> D{"Spread, average and timeouts OK?"}
  D -- yes --> H["Restart health tests, 1024 clean bits"]
  H --> O["Open the gate"]
  D -- no --> F{"64 choice patterns used?"}
  F -- yes --> X["Mark racer failed, gate stays closed"]
  F -- no --> W["Step the trim, or take a new choice pattern"]
  W --> B
```

The spread and average show how large the mismatch is. The winning edge shows its direction, which guides the coarse and medium steps. The choice stages have no known direction, so they are searched by trial.

### Measuring the spread

Differences between consecutive races cancel slow drift and need no average. Over 256 races the expected sum is 510 × σ².

| Result | Bits | Stops at | Meaning |
| --- | --- | --- | --- |
| `acc` | 15 | 16,384 | Sum of squared differences, each difference limited to 255 |
| `sum` | 20 | 786,432 | Sum of lap counts, which gives the average |
| `lead` | 9, signed | 255 | Finished races with `winner` = 1, minus those with `winner` = 0 |
| `tmo` | 5 | 31 | Races that timed out |

Each stops at a value past every limit below, so no decision depends on what follows, and the registers stay small. The last step can take `acc` and `sum` past that value, which means the same. Only the sign of `lead` is used.

A timeout adds nothing to acc, sum or lead, but counts as one of the 256 races. The race after it is not compared with the one before it.

`gp_stats` listens to one racer at a time. Hardware selects it, in this order of priority:

1. **Tuner:** the racer being calibrated.
2. **Spread check:** each open racer in turn.

The selection changes only between measurements. If the tuner needs `gp_stats` during a spread check, that check is dropped and its partial sums are cleared. A check is also dropped when the gate of its racer closes or the racer is disabled. Each check skips the race already running.

The host cannot read these results. It calculates its own from LAP data.

`gp_stats` squares a difference d by adding 1 + 3 + 5 + … + (2d − 1), one term per clock, so it needs no multiplier. The next result waits if it comes earlier than that. This happens only when a very short race follows a much longer one.

### Deciding the next trim

| Limit | `acc` | `sum` | `tmo` | Used for |
| --- | --- | --- | --- | --- |
| Accept | ≥ 12,750 (σ about 5) | 245,800 to 563,200 (960 to 2,200 laps on average) | ≤ 8 | Ending a calibration successfully |
| Warning | < 6,272 (σ about 3.5) | < 193,000 (754 laps) | > 8 | Spread check while running |
| Fail | < 4,608 (σ about 3) | < 174,300 (681 laps) | > 16 | Spread check while running |

The three limits are kept apart on purpose. The check repeats hundreds of times per second, so a racer accepted right at the warning limit would warn all the time.

The average matters because supply noise can also spread the lap counts. A long average race shows that the edges are well matched, so thermal noise had time to build up. The limits assume 0.5 ps of noise per lap, below the simulated 0.9 to 2.3 ps. The upper accept limit is only for speed: a longer race is good but slow. The values are fixed in hardware.

The lower lap limits are set for the slowest chip, with a 6.52 ns lap, and used on every chip. There, thermal noise of 0.5 ps per lap gives σ = 5, 3.5 and 3 at 960, 754 and 681 laps. On faster chips the same limits give a larger σ. On the slowest chips a race can take 14 µs, so their output can fall to about 70 kbit/s.

### Minimum laps

The limits above assume at least 0.5 ps of thermal noise per lap. If measurements on real chips show less, races must be longer, because supply noise could otherwise fill in the missing spread. MINLAPS selects stricter lap limits for this:

| MINLAPS | Accept, average laps | Warning | Fail | Gives thermal σ = 5 on the slowest chip with |
| --- | --- | --- | --- | --- |
| 0 | 960 to 2,200 | 754 | 681 | 0.5 ps |
| 1 | 1,300 to 3,000 | 1,021 | 922 | 0.32 ps |
| 2 | 1,700 to 3,000 | 1,335 | 1,205 | 0.21 ps |
| 3 | 2,000 to 3,000 | 1,570 | 1,418 | 0.17 ps |

`sum` is compared with 256 times these values. The `acc` and `tmo` limits stay the same. No level is weaker than level 0, so the setting cannot weaken the output. A new value applies to every result from then on, and the driver should start a calibration after changing it.

Longer races cost speed and calibration time. In a model of 2,000 racers per case, levels 1 to 3 failed on 0%, 0.3% and 1.5% at typical and took 11, 20 and 30 measurements. At level 3 the slowest chips failed on 8%, because the timeout of 16 µs is close.

**Those figures leave out flicker noise.** With the flicker noise from SPICE (0.12 to 0.26 ps from race to race) and the thermal noise each level is made for, 1,000 racers per case failed on:

| MINLAPS | Typical | Slow |
| --- | --- | --- |
| 0 | 0% | 0% |
| 1 | 0% | 0.3% |
| 2 | 1.3% | 58% |
| 3 | 15% | 100% |

Levels 2 and 3 may therefore not work on slow chips. SPICE gives 0.9 to 2.3 ps of thermal noise, so level 0 should be enough. Flicker noise can make up most of the spread, so a good spread does not prove enough thermal noise. The minimum average protects that.

### How the tuner decides

The average lap count shows the size of the mismatch and so picks the kind of step. The winning edge picks its direction. The search stops as soon as a setting is accepted.

![The tuner measures, decides and steps](drawings/tuner-steps.svg)

```mermaid
flowchart TB
  M["Measure: 256 races in gp_stats"] --> D["Decide: gp_limits, then the winner"]
  D -- OK --> P[Pass]
  D -- same winner --> S["Step the trim: coarse if under 124 laps"]
  D -- other winner or no step left --> N["New choice pattern"]
  S --> M
  N --> M
  N -- 64 used --> F["Failed: gate stays closed"]
```

The gate closes before the first measurement. A full search starts from coarse 0, medium 0 and the next choice pattern; a quick search starts from the current trim. After each measurement the tuner uses the first rule that applies:

1. **Accepted:** the search ends with Pass, and the health tests of the racer restart.
2. **Same winner as before, or first measurement with this pattern:** step the trim against the winning edge. The step is coarse if `sum` < 31,744 (under 124 laps on average) and coarse is not at its end; otherwise it is medium. After 9 timeouts the step is always medium, because the ring is almost matched.
3. **Other winner, or no step left:** take the next choice pattern from a 16-bit LFSR and keep the coarse and medium settings.
4. **All 64 patterns used:** the search ends with Failed. The failure flag is set and the gate stays closed. The starting pattern counts as the first of the 64.

The LFSR is x^16 + x^14 + x^13 + x^11 + 1, shifted right one step per new pattern. It starts from 0xACE1 at reset, which makes the first pattern 0xE270. It is never restarted, so a new search tries other patterns, and no two full searches start from the same trim. A quick search differs from a full one only in where it starts.

Besides the trim itself, the tuner stores only the last winner and the number of patterns used. The number of steps per pattern is limited by the trim range, so every search ends.

The limit of 124 laps is half a coarse step, 14 ps. Below that mismatch a coarse step would overshoot.

In a model of 20,000 racers this search failed on none at a typical chip, 0.02% at the fastest and 0.8% at the slowest. In SPICE it tuned all of 20 racers.

Two other searches were compared in the model, with an accept limit of 670 laps, where this one fails on about 0.05%. One that also stores the best result and undoes bad steps is no better. One that only tries new patterns, without stepping the trim after each, fails on 2.5%.

The direction is `(lead > 0) ^ pol`: 1 steps the code down, 0 steps it up. Timeouts do not count, and a tie counts as a win of edge 0. `pol` is the trim direction bit in CTRL. During a calibration, a measurement ends early once it has 9 timeouts. The spread check while running always completes its 256 races, because a shortened one would look like a failure.

A racer needs about 8 measurements on average, and 99.9% need at most 53, on a typical chip. A racer that cannot be tuned gives up after about 72, which takes roughly 10 ms because its races are short.

### Rules

- Offer a new trim code to the channel with a handshake. The channel holds the trim in use, and takes a new code only in CLEAR, while `start` is low. It then starts CLEAR again, so that a glitch in the ring is not counted as a lap. Ignore the first 4 races after a change.
- Calibrate only when the driver asks, or after a failure or an inhibit pause if AUTO_CAL is on. The gate of that racer closes first and opens only if the result passes.
- One racer at a time, the lowest number first: requests from CAL, then racers stopped by an inhibit pause, then failed ones. The next one starts as soon as the search of the present one has ended. The 1024 clean bits are left to its health gate, and a racer that fails there counts as a failed one like any other. One exception keeps the output going: a racer whose gate is open waits until no other racer is giving its 1024 bits, so never two working racers are out at once.
- A disabled racer waits until it is enabled, and its CAL bit reads 1 until then. If it is disabled during its search, that starts again later, and during its 1024 bits, these go on later. The other racers are calibrated meanwhile.
- A racer in manual mode is skipped, and its CAL bit clears. If it enters manual mode during its calibration, that ends without a verdict.
- In RAW and LAP, the selected racer waits for the host to read, so its calibration goes on only as fast as that. Each new trim restarts the data.
- Never tune on the ones/zeros ratio of the output. That would hide a weak source.
- A CAL request runs all enabled racers in any mode, including IDLE, although only the requested ones are tuned. The supply load is then the same as in RUN, and a tuned racer moves by about 0.04 ps per mV of supply change. The racers stop again afterwards if the mode is IDLE.

### Manual tuning

Manual mode is for bring-up and testing. It is set per racer and gives full control of the trim over I2C. The host does all measuring and deciding itself, so the chip needs no logic for it.

1. Select the racer in CTRL and set MANUAL. CAL and AUTO_CAL now skip this racer.
2. Write TRIM_STEP and TRIM_CHOICE. The gate of the racer closes at once, which also drops a result that waits for the other racers. The new setting is used from the next race.
3. Select LAP mode and read the races, two bytes each. The host calculates the spread, average, wins and timeouts as described under "Measuring the spread". The records have no gaps, so differences between consecutive races are valid. 256 races take about 12 ms at 400 kHz.
4. To use the trim in RUN, clear MANUAL and write CAL with quick search. The search starts from the present trim, and keeps it if it meets the accept limits. Otherwise the chip searches on from there.

A test script can sweep any set of trim codes this way, and RAW and LAP modes work at any setting. The host cannot open a gate. Only a calibration by the chip does that, so manual mode cannot create weak output.

Products always use automatic tuning. LOCK ends manual mode and blocks it until the next reset.

## Health tests and output

Every racer’s raw bit is tested before the XOR, because a failed source is invisible after it. The first two tests follow NIST SP 800-90B, and all three assume at least 0.5 bit of entropy per raw bit. The false alarm rate is 2⁻³⁰ for the repetition test and 2⁻²⁰ for the other two. A healthy racer has close to 1 bit, so real false alarms are far rarer.

| Test | Fails when |
| --- | --- |
| Repetition count | The same bit appears 61 times in a row. A race that times out also counts as a repeat |
| Adaptive proportion | The first bit of a 1024-bit window appears 793 times or more in that window |
| Pattern | In a window, 793 bits or more are equal to the bit two before them, or 793 or more differ from it. Checked at the end of the window |

The pattern test is for a ring that follows a periodic disturbance. Its lap counts then repeat, for example every 2 or 4 races. The bits 0101… and 0011… pass the first two tests, and the spread looks good. Longer patterns are not tested.

A failure closes the channel’s gate at once, without waiting for software, and sets a flag. The bit that completes the failure is already stopped. The gate opens again only after a successful calibration and 1024 clean bits.

The tests run only after a calibration has passed, and start from zero then. During the search a badly trimmed racer repeats its bits, which must not count as a failure. The 1024 clean bits are the first window.

Timeouts count because a racer that only times out gives no bits to test. The combiner would wait for it for ever, and so would the spread check of the others, which gives no more results. With this rule its gate closes after 61 races, about 1 ms, and the output goes on without it. Up to the fail limit of 16 timeouts in 256 races, the false alarm rate stays below 2⁻²⁷. A timeout does not count in the window of the other two.

### Output test

The same three tests also run on the combined bits, in RUN. They find what no test of a single racer can: two racers that give equal bits cancel each other in the XOR.

A failure does not tell which racer is to blame. So it counts as a health failure of every usable racer, and the shift register and the buffer are emptied. What follows is the same as for any other health failure: flags, alarm, interrupt and `AUTO_CAL`. All flags of the usable racers in FAIL rise together.

The output test starts from zero when no racer is usable. It does not hold back the first 1024 bits, because each racer has already passed its own tests. It is a second copy of `gp_health_gate`, without its gate.

### Spread check while running

`gp_stats` measures each racer in turn over 256 races, without changing its trim or interrupting its stream. The result has three levels:

| Level | Condition | Hardware does | Driver should |
| --- | --- | --- | --- |
| Good | Above the warning limit | Nothing | Nothing |
| Warning | Past the warning limit twice in a row | Sets the warning flag; the stream continues | Calibrate that racer soon |
| Failed | Past the fail limit twice in a row | Closes the gate and sets the failure flag | Calibrate that racer now, unless AUTO_CAL does it |

A good result ends a row, and so does a new calibration. A result past the fail limit is also past the warning limit. Two fails in a row set only the failure flag, because the racer no longer streams.

A disabled racer is not usable and is not checked. Its gate stays as it is, so it continues when it is enabled again. IDLE pauses the racers in the same way, and so does inhibit while AUTO_CAL is off.

Software can read these flags and start a calibration, but it cannot open a gate or clear a failure in any other way.

### From failure to calibration

Every racer has its own `gp_health_gate` and failure flags. `gp_stats`, `gp_tuner` and `gp_cal_ctrl` exist once and serve one racer at a time. `gp_cal_ctrl` decides which racer that is.

![A failure closes the gate before any repair](drawings/failure-control.svg)

```mermaid
flowchart TB
  subgraph P["One set per racer"]
    R["Racer: ring and trim setting"] --> H["gp_health_gate: tests every bit, passes clean bits"]
    H -- test fails --> F["Failure flag: closes the gate at once"]
  end
  subgraph T["Shared by all racers"]
    S["gp_stats: spread over 256 races"] -- result --> U["gp_tuner: quick, then full search"]
    Q["Requests: one racer at a time"] --> U
  end
  R -- laps, winner --> S
  S -- spread fails --> F
  F -- if AUTO_CAL --> Q
  U -- new trim --> R
  F -- IRQ --> D["gp_i2c_regs and software driver"]
  D -- CAL --> Q
```

After a passed calibration, the gate opens once the racer has given 1024 clean bits.

The gate never waits for the tuner or the driver. A failure starts a calibration by itself only when `AUTO_CAL` is on; otherwise the driver writes CAL. The retry rules are under Automatic recalibration.

While `gp_stats` measures a racer for the tuner, the spread check of the other racers pauses, typically for about 10 ms per calibration. Their health tests still run on every bit.

The combiner output is the XOR of the bits from all open channels. It produces a bit only when at least `MIN_USABLE` gates are open. By default one is enough: the output is the XOR of all healthy racers, and with one left it is that racer’s bits alone. Up to three racers can therefore fail before the output stops. STATUS shows which racers are usable, so a host can refuse output from a single one. While too few gates are open, the combiner takes and discards the bits of the open ones, so those racers keep running.

`alarm` goes high when fewer than `MIN_USABLE` enabled racers are healthy, and the output stops until enough recover. A racer becomes healthy when its gate opens. It stays healthy while it is only being calibrated, so that alone raises no alarm. It stops being healthy when:

- a health test or the spread check fails
- a calibration fails

A disabled racer does not count, but is healthy again when it is enabled. After reset no racer is healthy, so `alarm` is high until enough gates have opened.

### Modes

| Mode | DATA contents | Use |
| --- | --- | --- |
| 0 IDLE | Nothing, rings stopped | Power-up default |
| 1 RUN | XOR of all usable racers | Normal operation |
| 2 RAW | laps[1] of one racer | Entropy testing |
| 3 LAP | `{timeout, winner, laps[13:0]}` of one racer, high byte first | Characterisation |

RAW and LAP are the exceptions to gating and dropping. They bypass the health gate, because a weak racer must be measurable. Entropy tests need samples without gaps, so in these modes the selected channel sends a bit only while `valid` is 0. It holds its next result until I2C has taken the byte. A new trim code ends this wait: the held result is dropped, because it belongs to the old code, and the shift register starts again. The next data then come from the new trim.

In every mode but IDLE all enabled racers run, so the supply load is the same as in RUN. ENABLE can leave out the others. Both modes are blocked by LOCK.

## I2C and registers

The [datasheet](../datasheet.md) decides the addresses, the registers with their bits and reset values, and the transfers. This section has the rules behind them.

SCL and SDA are sampled by `clk` through two flops and a short glitch filter. No logic is clocked by SCL. The register pointer stays at 0x02, so a long read of DATA streams random bytes. The 16 bytes of the buffer can be read at any speed. Longer reads run at line speed only at 100 kHz; at 400 kHz, or with slow racers, some bytes come back empty. LEVEL tells how many bytes wait, so a host that reads no more than that never meets an empty one.

STATUS bit 0 and the ready pin are 1 while the buffer holds a byte. Reading DATA while it is 0 returns 0x00 and sets `underflow`. The flag stays set until STATUS is read, so one STATUS read after a block covers every byte in it. The host reads STATUS once before the block, to clear an old underflow. A new byte is taken from the buffer only after the host has acknowledged the previous one, so ending a read never causes an underflow.

### Output buffer

`gp_byte_fifo` holds up to 16 bytes between the shift register and I2C, in every mode. Two reads of 16 bytes give a 256-bit seed.

- It fills in about 1.2 ms on a typical chip. While it is full, new bits are dropped and the bytes in it stay, so they can be old. That does not make them less random, because no bit is given out twice.
- An alarm, a change of mode, a new racer in RAW or LAP and a new trim of that racer empty it together with the shift register. No byte from before a failure of the whole source can be read after the alarm.
- When one racer of several fails, the bytes stay: they are the XOR with at least one healthy racer.
- In RAW and LAP the selected racer waits for the host only when buffer and shift register are full. Samples stay without gaps.

### Lap timer

`gp_lap_timer` counts the clocks from the start of a race until the racer chosen by `SEL` has run 512 laps. It shows changes of temperature and supply, which change the lap time and call for a new calibration. LAPTIME holds the newest result, in every mode in which the racer runs.

- **It tells nothing about the random bit.** Every healthy race is longer than 512 laps, and the noise that decides the result only adds up until its end. The time to lap 512 is almost the same in every race.
- Lap time = (LAPTIME − 1.5) × 20 ns / 512: 104 is 4 ns, 168 is the slowest chip and 71 the fastest. The step is 1 to 1.5%. The host can add up the values of all racers for a finer one.
- A race that ends before 512 laps changes nothing. Another racer in `SEL` sets LAPTIME to 0 until it has a result.
- Only bit 9 of the running lap counter is used, through two flops. A single bit needs no check against samples that never were.

The FAIL and SPREAD bits of a racer clear only when it passes a calibration, or at reset. Clearing IRQ does not clear them.

All gates are closed after reset, so there is no output until a calibration has succeeded.

### Interrupt

The IRQ pin tells the driver about a failed racer without polling. It is low while any enabled IRQ bit is set.

- **Racer failure:** a health test, the spread check or a calibration has failed on any racer. A second racer failing later sets the bit again.
- **Spread warning:** a racer has passed the warning limit but still streams.
- **Alarm:** output has stopped because too few racers are healthy.
- **Calibration finished:** CAL has gone to 0, so all requested and automatic calibrations are done.

Bits are set by the event, not by the condition, and stay set until the driver clears them. The chip therefore raises no interrupt just after reset. FAIL and SPREAD show which racer is affected.

Hardware has already closed the gate when the failure interrupt arrives, so a slow driver costs output, never quality. This holds if thermal noise really is at least 0.5 ps per lap. Supply noise can also spread the lap counts, so the on-chip checks cannot prove it; bring-up must.

## Software driver

The driver decides when to calibrate, and whether the chip may also do it after a failure. The chip only reports its condition and refuses to output weak data.

**Start-up**

1. Read ID and CONFIG, then set the trim direction in CTRL and, if needed, MINLAPS.
2. **Product:** set LOCK. The chip turns AUTO_CAL on and starts a full calibration of all racers by itself.
3. **Test:** leave LOCK at 0. Write CAL for all racers with full search, or tune them in manual mode.
4. Wait until CAL reads 0, check in STATUS that enough racers are usable, then select RUN.

**While running**

1. Read LEVEL, then at most that many bytes from DATA. For a long block at 100 kHz, read STATUS, the block, then STATUS again, and keep the block only if `underflow` is 0.
2. On an interrupt, read IRQ and clear the bits that were set. Then read FAIL and SPREAD to find the racer.
3. Write CAL for that racer only, with quick search. The others keep the output going.
4. If quick search fails, try full search. If that fails too, leave its gate closed and report a fault.

If `alarm` is set, output has stopped. The driver calibrates all failed racers and reports a fault if the alarm stays.

A system without the IRQ wire polls STATUS instead, at least once per second. The driver should also start a quick calibration after a temperature change of about 20 °C or any change of supply voltage. LAPTIME shows both: store it after a calibration, and compare it from time to time.

### Automatic recalibration

`AUTO_CAL` is CTRL bit 4 and is 0 after reset. When it is 1, the chip handles a racer failure as follows:

1. The gate closes and the failure interrupt is set, exactly as without `AUTO_CAL`.
2. The chip runs a quick search on that racer, then a full search if the quick one fails. The second and third automatic calibration of a racer start with the full search: its spread can look good at a trim where its bits fail the health tests, and a quick search would accept that trim again.
3. If a search succeeds, the gate opens after 1024 clean bits. The interrupt bit stays set, so the driver still learns about the failure.
4. If the full search fails too, the gate stays closed until the driver acts. The same goes for a failed search that the driver or LOCK has started. `AUTO_CAL` therefore reacts only to the health tests and the spread check, never to a failed search.

Each racer gets at most 3 automatic calibrations. Only a CAL request for that racer gives it 3 again; clearing IRQ does not. This limit stops a faulty racer from recalibrating forever without anyone noticing.

`AUTO_CAL` does not react to warnings and skips racers in manual mode. If several racers fail, they are calibrated one after another, and a CAL request from the driver goes first.

**After inhibit:** when `AUTO_CAL` is on and the inhibit pin is released, the gates stay closed and the chip runs a quick calibration of every racer whose gate was open before the pause, and a full one if that fails. A racer that still passes keeps its trim. This does not use any of the 3 attempts. A calibration that inhibit interrupted starts again. A racer in manual mode is left alone. When `AUTO_CAL` is off, racing continues with the old trim and the driver writes CAL if needed.

## Threat model

The design assumes that an attacker has no physical access, or that the product around the chip is tamper resistant. The remaining threat is software that can reach the I2C bus.

| Threat | In scope | Response |
| --- | --- | --- |
| Software weakens the source through registers | Yes | LOCK, plus acceptance limits that software can only make stricter |
| Software reads raw bits or lap counts | Yes | LOCK disables RAW and LAP |
| Normal supply noise makes a weak racer look good | Yes, not an attack | Minimum average lap count |
| Temperature drift and ageing | Yes, not an attack | Spread check and health tests in hardware, calibration by the driver |
| Supply, clock or electromagnetic injection | No | Covered by the assumption |
| Reading or changing bytes on the I2C wires | No | Covered by the assumption |

Setting LOCK does the following:

1. Goes to IDLE, empties the shift register and the buffer, and restores ENABLE and TMAX to their reset values.
2. Closes all gates, ends manual mode, turns AUTO_CAL on, and freezes the trim direction and MINLAPS at their present values.
3. Starts a full calibration of all racers. There is no output until enough of them have passed.
4. Ignores later writes to the trim registers, MANUAL, ENABLE, TMAX, MINLAPS and those CTRL bits. IDLE, RUN, racer select, CAL and the interrupt registers still work.

LOCK is a register bit, not a fuse, because this is a test chip. Every reset clears it, so software that can reset the chip can reach the test modes again. A product needs a permanent lock, such as a pin strap or a lock fixed in the design.

A wrong trim direction set before LOCK makes tuning much slower, or makes it fail and raise `alarm`. The accept limits still apply, so it cannot weaken the output. Software can still stop the output, and it can read random bytes that another program needs. The host system must control who may use the bus.

## Tiny Tapeout flow

The project follows [ttihp-verilog-template](https://github.com/TinyTapeout/ttihp-verilog-template). Its GitHub Actions target `ihp-sg13cmos5l` with `tt-gds-action@ttihp27a`, and run the GDS build, precheck and gate-level test.

```text
info.yaml              tiles, top module, sources, pinout
docs/info.md           text for the Tiny Tapeout page
src/project.v          tt_um_msaare123_randprix
src/common/            I2C slave, synchroniser
src/randprix/          generator, modules gp_*
src/config.json        LibreLane settings, made from config_tt.json and config_randprix.json
macro/racer/           racer with real cells, and its finished layout
model/                 Python models, and params.toml with all ring values
spice/                 ring netlist, simulations and limits
test/                  cocotb tests, racer_model.v
```

`info.yaml` sets the clock to 50 MHz, the size to 2x2 and the top module to `tt_um_msaare123_randprix`.

### Area

A tile is about 202 × 155 µm, so 2x2 gives about 125,000 µm². The chip with its three racers fills 83.6% of the area inside the edge, 126,700 µm², and about 21,000 µm² are free. This is a real layout, with clean design rules, netlist check and timing.

Standard cells after layout, without the racers:

| Part | Area, µm² | Cells |
| --- | --- | --- |
| Flip-flops | 38,800 | 793 |
| Logic and buffers | 31,500 | |
| Buffers that the tools add for timing, 1,049 of them for hold time | 19,900 | 1,432 |
| Clock tree, with clock gates | 4,700 | |
| Total | 95,000 | |

Three choices keep it small:

- **Synthesis for area instead of speed.** The default is made for speed, and 50 MHz needs little of it.
- **Automatic clock gating.** A register with an enable needs a mux per bit to keep its value. Registers of 8 bits or more get one clock gate for all bits instead. That also saves delay cells. Gating from 4 or from 16 bits gives the same area within 1%.
- **The host does the measuring for manual tuning,** and the sums in `gp_stats` are only as wide as the limits need.

Before layout and with a simple synthesis, the blocks take:

| Block | Cell area, µm² | Flip-flops |
| --- | --- | --- |
| 4 × `gp_health_gate`, one of them for the output | 18,800 | 192 |
| 3 × `gp_racer_ch` with `gp_race_ctrl`, `gp_stop_det` and `gp_trim_dec` | 13,100 | 162 |
| `gp_byte_fifo` | 11,700 | 141 |
| `gp_stats` | 9,900 | 88 |
| `gp_i2c_regs` | 8,900 | 82 |
| Glue in `gp_trng_core` | 5,200 | 9 |
| `i2c_slave` | 3,600 | 40 |
| `gp_tuner` | 3,300 | 29 |
| `gp_cal_ctrl` | 3,200 | 27 |
| `gp_shift_reg`, `gp_sampler` and `gp_combiner` | 1,700 | 16 |
| `gp_lap_timer` | 1,300 | 17 |
| `gp_limits` | 1,100 | 0 |

The memory of the output buffer takes 128 flip-flops, and the running sums of `gp_stats` take 49.

### Special handling for the rings

These rules apply when the racer macro is built:

1. **Synthesis:** `(* keep *)` on every ring cell, including the dummy flip-flop and the dummy winner inverter. Without it, synthesis removes the dummy flip-flop. CI must count the cells in the racer netlist and fail if any are missing.
2. **Resizing and buffering:** mark the ring nets as do-not-touch, so the tools cannot insert buffers.
3. **Timing:** break the loop at each NAND and treat the lap counter as asynchronous.
4. **Layout:** half B is half A turned by 180 degrees around the centre of the macro, cell by cell and wire by wire. A mirror image does not work as well, because `ak` and `bk` would meet on the mirror line. The first counter flip-flop and the winner inverter sit next to half A, and their dummies in the turned places next to half B. Counter bits 1 to 13 sit in the rows below, outside the ring.
5. **Lint:** the ring is an intentional combinational loop, so its lint warning is waived.
6. **Ring order:** a script checks the netlist against the rules for the ring cells: no muxes or tri-state gates, select on pin B, matching parity, and both dummies present on bk.

### Placing the racer macro

The racer is a hardened macro, not part of a flat design. All racers then have identical wiring, and one extracted simulation covers them all. Tiny Tapeout has an [SRAM macro example](https://github.com/TinyTapeout/ttihp-cmos5l-sram-example) for the same process and build action, so this route is supported. That example is not proven in silicon.

- **Power:** a tile has only vertical Metal4 power stripes, and the standard power step cuts them around macros. The racer therefore needs its own vertical Metal4 columns for `VPWR` and `VGND`, in line with the tile’s stripes. An extra build step in `macro/power/`, as in the example, runs the stripes across the racers.
- **Wiring:** signals inside the racer use only Metal1 to Metal3. The rest of Metal4 above it is blocked, so that no other signal crosses the ring.
- **Placement:** all copies have the same orientation and sit away from the I2C pins.
- **Files:** `macro/racer/` holds the layout (GDS), outline (LEF), netlist and extracted wiring. They change only together with new SPICE checks.
- **Area:** a racer takes 60.48 × 60.48 µm.
- **Checks after every build:** the stripes connect to every racer, the layout matches the netlist (LVS), and the power report shows no unconnected parts.

## Verification

No single simulator covers both the ring physics and the digital control, so each gets its own method.

The racer has been simulated in SPICE: neutrality at all corners, trim steps, mismatch, tuning, temperature, supply, noise, disturbance between racers and complete races. The corner, mismatch, tuning, race-ending and noise runs use the extracted wires of the macro. Not covered are flicker noise on silicon and complete races with noise. The numbers are in [racer-spice-results.md](racer-spice-results.md).

| Level | Tool | Checks | Pass criterion |
| --- | --- | --- | --- |
| Ring | ngspice, IHP models | Launch, collapse, lap time and drift, with the first counter flop connected | Edges collapse at all corners and never settle at a stable spacing. The count stays clean while the last pulses shrink, or the errors are shown to be harmless |
| Trim | ngspice | Drift for each coarse, medium and choice setting | Medium and choice stages together cover a full coarse step |
| Mismatch | ngspice Monte Carlo | Spread of drift over 100+ runs | At least 95% have a setting between 0.8 and 1.8 ps |
| Noise | ngspice with injected noise | Noise per lap s | At least 0.2 ps. All limits are recalculated from the result |
| Statistics | Python race model | σ, bias, timeouts | σ ≥ 5 on at least 95% of racers, false warnings rarer than one per day |
| RTL | cocotb + Verilator, behavioural racer | Every mode, tuning, faults, I2C | All tests pass |
| Proofs | yosys, see [formal/README.md](../../formal/README.md) | Rules of the control logic, for every input: health gate, race control, calibration | All proven, and every property fails on a broken design |
| Gate level | Tiny Tapeout CI | I2C, registers, reset, one calibration, output | Passes with the behavioural racer in place of the macro |
| Layout | ngspice with extracted wiring | Repeats the ring and trim checks | Same limits |
| Temperature | ngspice | Change of drift at a fixed trim setting over temperature and supply | Known drift per 10 °C, and how often a product must recalibrate |

The PDK needs OpenVAF to compile its transistor model before ngspice can use it.

### Behavioural racer for RTL tests

A zero-delay ring hangs an RTL simulator. This model has the same ports and replaces `racer.v` in the tests. It turns `sel` into an offset in ps.

- The gap starts at 2030 ps, half of a 4.07 ns lap. It closes at once when it falls below 300 ps.
- Each lap changes it by the racer’s own offset, the effect of its trim setting and Gaussian noise. Each choice bit has its own small random effect.
- The race ends when the gap reaches 300 ps (`winner` = 0) or 3770 ps (`winner` = 1). This sign is a convention of the model; on the chip `pol` corrects it. After a timeout `winner` has no meaning. The last lap is sometimes not counted, more often for one value of the lowest counter bit. The difference is a parameter, 0.03 laps by default. Which value loses the lap is a second parameter, 0 by default, because in SPICE it depends on the winner.
- Defaults per lap: offset 20 ps, coarse step 28 ps, medium step 5 ps, choice differences about 3 ps, noise 0.5 ps. All are parameters. They come from one parameter file made from the SPICE results, which the Python race model also uses. Control tests set the last-lap difference to 0 and use a fixed random seed, so they are repeatable.

### Gate-level test

In the gate-level netlist each racer macro is still a separate module, so the behavioural racer can replace it, as in the RTL tests. The test can therefore cover tuning, health tests and output, not only I2C.

### Fault tests

- One racer stuck: it leaves the XOR and the output continues from the others.
- One racer repeats its bits every 2 or 4 races: its gate closes at the end of the window.
- Two racers give equal bits: the output test fails both, and the buffer is emptied.
- All racers stuck: `alarm` rises and the output stops.
- One racer only times out, while open or just after its search: it fails after 61 races, the output continues from the others, and other calibrations go on.
- A trim written while the racer's result waits, also during inhibit: it is taken, and the bus stays free.
- Perfectly matched ring: the timeout fires and the tuner steps away.
- Offset that drifts during RUN: the warning flag rises first, the gate closes if nothing is done, and a calibration restores it.
- Mismatch beyond the trim range: the racer is marked failed.
- Large spread with short races: the racer is rejected on its average.
- After LOCK: every blocked write is ignored, and RAW and LAP cannot be entered.
- Stream rules: tvalid and tdata hold until tready on every AXI-Stream link, checked by assertions.
- No I2C reads for a long time: racers keep running, the buffer keeps its 16 bytes, and newer bits are dropped.
- Alarm with a full buffer: no byte of it can be read.
- A gate closes while its bit is waiting: that bit never reaches the output.
- Two reads close together from an empty buffer: the second is invalid until 8 new bits have arrived, and no bit appears in both.
- I2C at 400 kHz: registers read and write correctly, and every byte marked valid holds 8 new bits.
- IRQ: each event pulls the pin low if enabled, clearing releases it, and a second failure during handling is not lost.
- AUTO_CAL on: a failed racer recovers without the driver, and stops after 3 attempts. AUTO_CAL off: nothing happens until CAL is written.
- Manual mode: trim changes only when written, CAL and AUTO_CAL skip the racer, and a weak setting never reaches RUN output. A good trim set by the host is accepted by a quick CAL and kept.
- LOCK: ends manual mode, turns AUTO_CAL on and calibrates by itself.
- Reset without a clock: start stays 0 and no ring runs.
- CAL in IDLE: all enabled racers run, only the requested ones change trim, and all stop afterwards.
- Inhibit during RUN: no timeouts, failures or used attempts. After release with AUTO_CAL on, no bit leaves before a quick calibration has passed.
- Bit balance: over 100,000 races with a last-lap difference of 0.03, the raw bit is 1 in 49.5 to 50.5% of them. The same test on laps[0] must fail.

## Bring-up on silicon

Test the racers one at a time with manual trim before trusting the calibration.

1. Read ID and write and read back registers, with all rings disabled.
2. Enable one racer. Check the divided lap clock on a scope.
3. In manual mode, sweep all coarse and medium settings, then several hundred choice patterns. Plot average laps and σ for each, calculated from LAP data.
4. Start a full calibration through CAL and compare its choice with the sweep.
5. In RAW mode, collect at least 1,000,000 bits per racer. Run the NIST SP 800-90B estimators on them.
6. Repeat over temperature and, if the board allows it, supply voltage. Log trim against temperature.
7. Compare σ between racers. Changes that hit all of them together point to supply noise, not thermal noise.

The entropy claim must rest on RAW and LAP data. RUN output is an XOR and can look perfect with weak sources. RAW, LAP and manual trim must therefore stay in every version of the chip.

## Risks

| Risk | Effect | Response |
| --- | --- | --- |
| Trim steps too coarse or uneven | Racers cannot be tuned | Wide trim range, 64 choice patterns, manual trim |
| Real noise below 0.2 ps per lap | σ too small or races too long | MINLAPS, longer timeout |
| Edges interact through the supply | Races lock or show false spread | Small in SPICE; confirm on silicon by comparing racers |
| Tools alter the ring | Mismatch or a dead ring | Do-not-touch rules, automatic cell count |
| Racer macro gets no power or fails the checks | Dead racers, or a build that fails | Power check and LVS on every build |
| New process, no silicon data | Models may be off | Wide trim range, manual override |
