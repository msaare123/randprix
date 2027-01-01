# RANDPRIX: true random number generator

Tiny Tapeout TTIHP27a, IHP SG13CMOS5L, 2x2 tiles, top module `tt_um_msaare123_randprix`

**PRELIMINARY, revision 0.1.** Values come from simulation, layout and calculation. No silicon has been measured.

## 1. Features

- True random number generator with three edge-racing ring oscillators
- Self-calibration, continuous health tests, automatic repair after a failure
- Output buffer of 16 bytes
- Lap timer, to notice changes of temperature and supply
- I2C, 100 and 400 kHz, four selectable addresses, no clock stretching
- Open-drain interrupt output
- Single 50 MHz clock

## 2. Block diagram

```text
              +-----------------------------------------+
 SCL uio[2] ->|  I2C       +-------------------------+  |
 SDA uio[1] <>| slave <--->| racers, tests, registers |-|--> IRQ uio[0]
              |            +-------------------------+  |
              +-----------------------------------------+
```

## 3. Pin description

| Pin | Name | Type | Description |
| --- | --- | --- | --- |
| `clk` | CLK | I | Clock, 50 MHz |
| `rst_n` | RST_N | I | Reset, active low. Erases the settings |
| `ui_in[1:0]` | A1, A0 | I | Low bits of the I2C address. Change only while the bus is idle |
| `ui_in[2]` | INHIBIT | I | 1 = all rings stopped |
| `uio[0]` | IRQ | OD | Interrupt, active low |
| `uio[1]` | SDA | I/OD | I2C data |
| `uio[2]` | SCL | I | I2C clock |
| `uo_out[2:0]` | MON2 to MON0 | O | Lap clock / 256 of racers 2 to 0. RAW and LAP modes only |
| `uo_out[4]` | READY | O | 1 = random byte available |
| `uo_out[5]` | ALARM | O | 1 = too few healthy racers. 1 after reset |
| `uo_out[6]` | RAW | O | Raw bit. RAW and LAP modes only |
| `uo_out[7]` | RAW_VALID | O | Raw bit valid. RAW and LAP modes only |

I = input, O = output, OD = open drain, external pull-up required. Pins not listed have no function.

### 3.1 Demo board

Pins of the RP2350B on the ETR demo board, from the [Tiny Tapeout firmware](https://github.com/TinyTapeout/tt-micropython-firmware/blob/main/src/ttboard/pins/gpio_map_dbv3.py). It is not confirmed that this board ships with TTIHP27a.

| Pin | RP2350B |
| --- | --- |
| `clk` | GPIO 16, PWM |
| `rst_n` | GPIO 14 |
| `ui_in[1:0]` | GPIO 18, 17 |
| `ui_in[2]` | GPIO 19 |
| `uio[0]` | GPIO 25 |
| `uio[1]` | GPIO 26, I2C1 SDA |
| `uio[2]` | GPIO 27, I2C1 SCL |
| `uo_out[4]`, `uo_out[5]` | GPIO 37, 38 |

On the older RP2040 boards SDA and SCL are GPIO 22 and 23, also I2C1.

- **Pull-ups:** the board has none on `uio`. SDA and SCL need 4.7 kΩ to 3.3 V, for example on the bidirectional Pmod connector, from pins 2 and 3 to pin 6. The pull-ups inside the RP2350, 32 to 86 kΩ, are enough for IRQ, and for a first try of the bus at 20 kHz.
- **Pull-downs:** the Tiny Tapeout firmware sets them on `uio`. The `I2C` class of MicroPython replaces them with pull-ups on SDA and SCL. For the IRQ pin use `Pin(25, Pin.IN, Pin.PULL_UP)`.
- **Pmod boards:** the I2C standard for Pmod has SDA on `uio[3]`, so its boards do not fit directly.
- **Clock:** PWM divides the system clock by whole numbers. 150 MHz / 3 = 50 MHz, at 33% duty. 125 MHz cannot give 50 MHz, so an RP2040 needs another system clock, for example 100 MHz.

## 4. Characteristics

### 4.1 Recommended operating conditions

| Parameter | Min | Typ | Max | Unit |
| --- | --- | --- | --- | --- |
| Core supply | 1.08 | 1.20 | 1.32 | V |
| Clock frequency | | 50 | 50 | MHz |
| Chip temperature, digital logic (1) | −40 | 25 | 125 | °C |
| Chip temperature, tuned racers (2) | −20 | 27 | 85 | °C |

1. Static timing analysis after layout, at the three corners of 4.2.
2. SPICE. Recalibrate after a change of about 20 °C or of the supply voltage.

Pin levels and currents: see the documentation of the Tiny Tapeout board.

### 4.2 Timing slack at 50 MHz

| Corner | Setup | Hold | Unit |
| --- | --- | --- | --- |
| Slow, 125 °C, 1.08 V | 2.5 | 0.60 | ns |
| Typical, 25 °C, 1.20 V | 9.0 | 0.28 | ns |
| Fast, −40 °C, 1.32 V | 11.4 | 0.10 | ns |

Includes 0.25 ns of clock uncertainty and 5% on delays.

### 4.3 Performance

| Parameter | Condition | Value | Unit |
| --- | --- | --- | --- |
| Random bit rate | Typical chip | ≥ 100 | kbit/s |
| | Slowest chip | about 70 | kbit/s |
| Buffer full again after 16 bytes | Typical chip | ≤ 1.3 | ms |
| Calibration, all racers | Design target | < 300 | ms |

## 5. I2C interface

### 5.1 Device address (7 bits)

| A1 A0 | Address |
| --- | --- |
| 0 0 | 0x28 |
| 0 1 | 0x29 |
| 1 0 | 0x2A |
| 1 1 | 0x2B |

### 5.2 Transfers

```text
Write   S | addr+W | register | data | data | ... | P
Read    S | addr+W | register | Sr | addr+R | data | data | ... | P
```

| Property | Behaviour |
| --- | --- |
| Register pointer after a data byte | Increments, except at DATA |
| Pointer bits used | All. Unused registers read 0x00 and ignore writes. A pointer above 0x1F stays at an unused register |
| DATA read with no byte available | 0x00, sets UNDERFLOW |

## 6. Generator

### 6.1 Register map

| Addr | Name | Access | Reset | Function |
| --- | --- | --- | --- | --- |
| 0x00 | CTRL | RW | 0x00 | Mode and options |
| 0x01 | STATUS | R | 0x04 | Status |
| 0x02 | DATA | R | - | Random byte |
| 0x03 | CAL | RW | 0x00 | Calibration |
| 0x04 | ENABLE | RW | 0x07 | [n] racer n in use |
| 0x0A | FAIL | R | 0x00 | [3:0] health failure: weak or patterned bits, or 61 equal bits or timeouts in a row. All usable racers together: the combined output has failed. [7:4] tuning failure |
| 0x0B | TMAX | RW | 0xC8 | Race timeout, units of 4 clocks. If it is too short for the races, a racer in use fails after 61 timeouts in a row |
| 0x0D | MINLAPS | RW | 0x00 | [1:0] minimum average laps: 960, 1,300, 1,700, 2,000 |
| 0x0F | ID | R | 0xE7 | Identification |
| 0x10 | TRIM_STEP | RW | 0x00 | [3:0] coarse, −4 to 4; [7:4] medium, −3 to 3; signed |
| 0x11 | TRIM_CHOICE_A | RW | 0x00 | Choice bits, half A |
| 0x12 | TRIM_CHOICE_B | RW | 0x00 | Choice bits, half B |
| 0x13 | MANUAL | RW | 0x00 | [0] manual trim |
| 0x17 | LOCK | RW | 0x00 | [0] write 1 to lock |
| 0x18 | CONFIG | R | 0x0B | [2:0] racers built, [5:3] minimum usable racers |
| 0x19 | SPREAD | R | 0x00 | [3:0] warning, [7:4] failure |
| 0x1A | IRQ | RW1C | 0x00 | Interrupt flags |
| 0x1B | IRQ_EN | RW | 0x05 | Interrupt enable, bits as IRQ |
| 0x1C | LEVEL | R | 0x00 | [4:0] random bytes that can be read, 0 to 16 |
| 0x1D | LAPTIME | R | 0x00 | Time of 512 laps of the racer in CTRL.SEL, see 6.9. 0 = no result yet |

Four-bit fields with one bit per racer: racer 0 is the lowest. TRIM_STEP, TRIM_CHOICE and MANUAL act on the racer in CTRL.SEL. Trim can be written only while MANUAL = 1. TRIM_STEP values outside the range are limited to its nearest end, and reading back shows the value used.

### 6.2 CTRL (0x00)

| Bit | Name | Description |
| --- | --- | --- |
| 1:0 | MODE | 0 IDLE, 1 RUN, 2 RAW, 3 LAP |
| 3:2 | SEL | Racer for RAW, LAP, trim and LAPTIME |
| 4 | AUTO_CAL | 1 = recalibrate a failed racer automatically, at most 3 times. A write to CAL allows 3 more |
| 5 | - | Reserved |
| 6 | TRIM_DIR | Trim direction |
| 7 | - | Reserved |

| Mode | DATA |
| --- | --- |
| IDLE | None, rings stopped |
| RUN | XOR of all usable racers |
| RAW | Bits of racer SEL, no health tests. Evaluation only |
| LAP | `{timeout, winner, laps[13:0]}` of racer SEL, high byte first. Evaluation only |

### 6.3 STATUS (0x01)

| Bit | Name | Description |
| --- | --- | --- |
| 0 | VALID | Random byte available |
| 1 | CAL_NEEDED | Any warning or failure |
| 2 | ALARM | Too few healthy racers, output stopped |
| 3 | UNDERFLOW | DATA was read without a byte. Cleared by reading STATUS |
| 7:4 | USABLE | Racer usable |

### 6.4 CAL (0x03)

| Bit | Write | Read |
| --- | --- | --- |
| 3:0 | Racers to calibrate, one after another | Racers not finished, also in automatic calibrations |
| 4 | 1 = full search, 0 = quick search | 0 |

A racer is finished when its gate has opened, or when its search or a health test has failed.

### 6.5 IRQ (0x1A) and IRQ_EN (0x1B)

| Bit | Event |
| --- | --- |
| 0 | Racer failure |
| 1 | Spread warning |
| 2 | Alarm |
| 3 | Calibration finished |

The IRQ pin is low while any enabled flag is set.

### 6.6 LOCK (0x17)

Writing 1:

- Sets MODE = IDLE and AUTO_CAL = 1, and resets ENABLE, TMAX and MANUAL
- Starts a full calibration of all racers
- Blocks RAW and LAP
- Makes all settings read-only, except CTRL.MODE, CTRL.SEL, CAL, IRQ and IRQ_EN

Cleared only by reset. Set TRIM_DIR and MINLAPS before, if needed.

### 6.7 Start-up sequence

| Step | Access | Value |
| --- | --- | --- |
| 1 | Read ID | 0xE7 |
| 2 | Write LOCK | 0x01 |
| 3 | Read CAL until | [3:0] = 0 |
| 4 | Read STATUS | USABLE ≠ 0 |
| 5 | Write CTRL | 0x01 (RUN) |

### 6.8 Reading random data

For up to 16 bytes, at 100 or 400 kHz:

1. Read LEVEL until it is high enough.
2. Read at most that many bytes from DATA.

For longer blocks, at 100 kHz:

1. Read STATUS to clear UNDERFLOW.
2. Read a block from DATA.
3. Read STATUS. UNDERFLOW = 1: discard the block.

An alarm or a change of mode empties the buffer. Check STATUS after a read: with ALARM = 1, discard it. The output is not hashed: use it to seed a cryptographic generator on the host.

### 6.9 Lap time

LAPTIME is renewed in every race of the racer in CTRL.SEL that has 512 laps or more, in RUN, RAW and LAP.

```text
lap time = (LAPTIME - 1.5) x 20 ns / 512            104 = 4.0 ns
```

1. After a calibration, read LAPTIME for each racer and store it.
2. Read it again from time to time. If it has changed by 2 or more, start a quick calibration.

After a change of SEL, LAPTIME is 0 until the next result, at most about 20 µs.

## 7. Security notes

- No protection against power analysis, probing, or faults from clock and supply.
- The quality of the random data must be confirmed on silicon. Hashed bytes look perfect also when the racers are weak, so judge the racers by RAW and LAP.

## 8. Physical data

| Parameter | Value |
| --- | --- |
| Tiles | 2x2 |
| Fill | 83.6% |

## 9. Related documents

| Document | Content |
| --- | --- |
| [Architecture](design/architecture_randprix.md) | Behaviour of the generator |
