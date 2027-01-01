# RANDPRIX: true random number generator with Ascon-AEAD128 crypto device

Tiny Tapeout TTIHP27a, IHP SG13CMOS5L, 2x2 tiles, top module `tt_um_msaare123_randprix`

**PRELIMINARY, revision 0.1.** Values come from simulation, layout and calculation. No silicon has been measured.

## 1. Features

- True random number generator with two edge-racing ring oscillators
- Self-calibration, continuous health tests, automatic repair after a failure
- Two random streams: as the racers make it, or conditioned with Ascon-XOF128
- Ascon-AEAD128 encryption and decryption (NIST SP 800-232)
- Two 128-bit key slots, write-only for the host
- Keys from the generator, from the host, or derived with Ascon-XOF128
- Encryption nonces made on the chip
- I2C, 100 and 400 kHz, four selectable address pairs, no clock stretching
- Separate open-drain interrupt output for each device
- Single 50 MHz clock

## 2. Block diagram

```text
              +--------------------------------------------------+
              |            +---------------------------+         |
              |        +-->| Generator   (0x28)        |-- IRQ --|--> uio[0]
              |        |   | racers, tests, registers  |         |
 SCL uio[2] ->|  I2C   |   +-------------+-------------+         |
 SDA uio[1] <>| slave -+                 | random bits           |
              |        |   +-------------v-------------+         |
              |        +-->| Paddock     (0x2C)        |-- IRQ --|--> uio[3]
              |            | Ascon, key slots 0 and 1  |         |
              |            +---------------------------+         |
              +--------------------------------------------------+
```

Each random bit goes to one device only.

## 3. Pin description

| Pin | Name | Type | Description |
| --- | --- | --- | --- |
| `clk` | CLK | I | Clock, 50 MHz |
| `rst_n` | RST_N | I | Reset, active low. Erases keys and settings |
| `ui_in[1:0]` | A1, A0 | I | Low bits of both I2C addresses. Change only while the bus is idle |
| `ui_in[2]` | INHIBIT | I | 1 = all rings stopped |
| `uio[0]` | IRQ_G | OD | Generator interrupt, active low |
| `uio[1]` | SDA | I/OD | I2C data |
| `uio[2]` | SCL | I | I2C clock |
| `uio[3]` | IRQ_P | OD | Paddock interrupt, active low |
| `uo_out[1:0]` | MON1, MON0 | O | Lap clock / 256 of racers 1 and 0. RAW and LAP modes only |
| `uo_out[4]` | READY | O | 1 = random byte available |
| `uo_out[5]` | ALARM | O | 1 = too few healthy racers. 1 after reset |
| `uo_out[6]` | RAW | O | Raw bit. RAW and LAP modes only |
| `uo_out[7]` | RAW_VALID | O | Raw bit valid. RAW and LAP modes only |

I = input, O = output, OD = open drain, external pull-up required. IRQ_G and IRQ_P may be wired together. Pins not listed have no function.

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
| `uio[3]` | GPIO 28 |
| `uo_out[4]`, `uo_out[5]` | GPIO 37, 38 |

On the older RP2040 boards SDA and SCL are GPIO 22 and 23, also I2C1.

- **Pull-ups:** the board has none on `uio`. SDA and SCL need 4.7 kΩ to 3.3 V, for example on the bidirectional Pmod connector, from pins 2 and 3 to pin 6. The pull-ups inside the RP2350, 32 to 86 kΩ, are enough for IRQ_G and IRQ_P, and for a first try of the bus at 20 kHz.
- **Pull-downs:** the Tiny Tapeout firmware sets them on `uio`. The `I2C` class of MicroPython replaces them with pull-ups on SDA and SCL. For the IRQ pins use `Pin(25, Pin.IN, Pin.PULL_UP)`, and the same with 28.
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
| Slow, 125 °C, 1.08 V | 5.5 | 0.61 | ns |
| Typical, 25 °C, 1.20 V | 7.1 | 0.29 | ns |
| Fast, −40 °C, 1.32 V | 8.0 | 0.11 | ns |

Includes 0.25 ns of clock uncertainty and 5% on delays.

### 4.3 Performance

| Parameter | Condition | Value | Unit |
| --- | --- | --- | --- |
| Random bit rate | Typical chip | ≥ 100 | kbit/s |
| | Slowest chip | about 70 | kbit/s |
| Calibration, both racers | Design target | < 200 | ms |
| Encryption rate, long messages (1) | I2C 400 kHz | about 12.5 | kB/s |
| | I2C 100 kHz | about 4 | kB/s |
| Wait after each full 16-byte block (2) | | 0.31 | ms |
| Wait at start of a message, after the nonce (2) | | 0.48 | ms |
| Wait at end of a message, before the tag (2) | | 0.51 | ms |
| Conditioned random bytes, RANDOM (3) | 110 kbit/s of random bits, I2C 400 kHz | about 2.4 | kB/s |
| First bytes of RANDOM (3) | The same | about 11 | ms |
| KEY random | Random bits not limiting | about 6 | ms |
| DERIVE, without bus transfers (2) | | 3.4 | ms |

1. Calculated, including bus transfers.
2. Simulated from the STOP of the transfer: 15,550, 24,100, 25,500 and 170,900 clock cycles.
3. Simulated.

## 5. I2C interface

### 5.1 Device addresses (7 bits)

| A1 A0 | Generator | Paddock |
| --- | --- | --- |
| 0 0 | 0x28 | 0x2C |
| 0 1 | 0x29 | 0x2D |
| 1 0 | 0x2A | 0x2E |
| 1 1 | 0x2B | 0x2F |

### 5.2 Transfers

```text
Write   S | addr+W | register | data | data | ... | P
Read    S | addr+W | register | Sr | addr+R | data | data | ... | P
```

| Property | Generator | Paddock |
| --- | --- | --- |
| Register pointer after a data byte | Increments, except at DATA | Unchanged |
| Pointer bits used | All. Unused registers read 0x00 and ignore writes. A pointer above 0x1F stays at an unused register | [1:0] |
| DATA read with no byte available | 0x00, sets UNDERFLOW | 0x00, stops the operation |

## 6. Generator

### 6.1 Register map

| Addr | Name | Access | Reset | Function |
| --- | --- | --- | --- | --- |
| 0x00 | CTRL | RW | 0x00 | Mode and options |
| 0x01 | STATUS | R | 0x04 | Status |
| 0x02 | DATA | R | - | Random byte |
| 0x03 | CAL | RW | 0x00 | Calibration |
| 0x04 | ENABLE | RW | 0x03 | [n] racer n in use |
| 0x0A | FAIL | R | 0x00 | [3:0] health failure: weak bits, or 61 equal bits or timeouts in a row. [7:4] tuning failure |
| 0x0B | TMAX | RW | 0xC8 | Race timeout, units of 4 clocks. If it is too short for the races, a racer in use fails after 61 timeouts in a row |
| 0x0D | MINLAPS | RW | 0x00 | [1:0] minimum average laps: 960, 1,300, 1,700, 2,000 |
| 0x0F | ID | R | 0xE7 | Identification |
| 0x10 | TRIM_STEP | RW | 0x00 | [3:0] coarse, −4 to 4; [7:4] medium, −3 to 3; signed |
| 0x11 | TRIM_CHOICE_A | RW | 0x00 | Choice bits, half A |
| 0x12 | TRIM_CHOICE_B | RW | 0x00 | Choice bits, half B |
| 0x13 | MANUAL | RW | 0x00 | [0] manual trim |
| 0x17 | LOCK | RW | 0x00 | [0] write 1 to lock |
| 0x18 | CONFIG | R | 0x0A | [2:0] racers built, [5:3] minimum usable racers |
| 0x19 | SPREAD | R | 0x00 | [3:0] warning, [7:4] failure |
| 0x1A | IRQ | RW1C | 0x00 | Interrupt flags |
| 0x1B | IRQ_EN | RW | 0x05 | Interrupt enable, bits as IRQ |

Four-bit fields with one bit per racer: racer 0 is the lowest. TRIM_STEP, TRIM_CHOICE and MANUAL act on the racer in CTRL.SEL. Trim can be written only while MANUAL = 1. TRIM_STEP values outside the range are limited to its nearest end, and reading back shows the value used.

### 6.2 CTRL (0x00)

| Bit | Name | Description |
| --- | --- | --- |
| 1:0 | MODE | 0 IDLE, 1 RUN, 2 RAW, 3 LAP |
| 3:2 | SEL | Racer for RAW, LAP and trim |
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

IRQ_G is low while any enabled flag is set.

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

1. Read STATUS to clear UNDERFLOW.
2. Read a block from DATA.
3. Read STATUS. UNDERFLOW = 1: discard the block.

Use 100 kHz for long blocks. At 400 kHz, read a byte when READY or VALID is 1. The output is not hashed: use it to seed a cryptographic generator on the host, or read conditioned bytes from Paddock, see 7.11.

## 7. Paddock

### 7.1 Register map

| Addr | Name | Access | Reset | Function |
| --- | --- | --- | --- | --- |
| 0x0 | CMD | W | - | Command. Reads 0x00 |
| 0x1 | STATUS | R | 0x00 | Status |
| 0x2 | DATA | RW | - | Data of the operation |
| 0x3 | ID | R | 0xE8 | Identification |

### 7.2 CMD (0x0)

| Bit | Name | Description |
| --- | --- | --- |
| 2:0 | CODE | Command, see 7.4 |
| 3 | SLOT | Key slot |
| 4 | PARENT | Type of a new key: 0 = data, 1 = parent |
| 5 | IRQ | 1 = use IRQ_P for this operation |
| 6 | STREAM | 1 = RANDOM. Only with CODE 4, any other start command is ignored |
| 7 | - | Write 0 |

### 7.3 STATUS (0x1)

| Bit | Name | Description |
| --- | --- | --- |
| 0 | ACTIVE | Operation in progress |
| 1 | TAG_OK | Last operation was DEC with a correct tag. Cleared by every start command, also an ignored one |
| 2 | CAN_READ | DATA can be read |
| 3 | CAN_WRITE | DATA can be written |
| 5:4 | FULL | Slot 1, slot 0 holds a key |
| 7:6 | IS_PARENT | Slot 1, slot 0 holds a parent key |

### 7.4 Commands

| Code | Command | Condition | Host data |
| --- | --- | --- | --- |
| 0 | STOP | None | None. Ends and erases the operation |
| 1 | ZERO | None | None. Erases SLOT |
| 2 | END | Operation ENC or DEC | None. Ends associated data, then text |
| 3 | DERIVE | Other slot: parent key. SLOT: no parent key | Write 8 bytes `id` |
| 4 | KEY random | SLOT: no parent key. Generator in RUN | None |
| 4, STREAM = 1 | RANDOM | None. Generator in RUN. SLOT and PARENT have no function | See 7.11 |
| 5 | KEY host | SLOT: no parent key | Write 16 bytes key |
| 6 | ENC | SLOT: data key. Generator in RUN | See 7.6 |
| 7 | DEC | SLOT: data key | See 7.7 |

One operation at a time. If the slot condition is not met, the command is ignored and ACTIVE stays 0. After KEY and DERIVE, check FULL. STOP and ZERO are done when ACTIVE = 0.

KEY random, RANDOM and ENC take random bits, which come only in RUN. If the generator is healthy but in IDLE, RAW or LAP, or stopped by INHIBIT, there is no alarm: the operation waits with ACTIVE = 1. It goes on when the generator is back in RUN, and STOP ends it. Bits of RAW and LAP are never used.

### 7.5 Keys

| Type | Use | Refill |
| --- | --- | --- |
| Data | ENC, DEC | Any time |
| Parent | DERIVE into the other slot | After ZERO |

```text
KEY random   XOF128(64 bytes from the generator)                       first 16 bytes
DERIVE       XOF128(type[8 bytes] || parent key[16] || id[8])          first 16 bytes
             type = 8 x 0x00 for a data key, 8 x 0xFF for a parent key
```

Keys are lost at reset and power-off. For a lasting key, load the same parent key and derive with the same `id`.

### 7.6 ENC sequence

| Step | Wait for | Access |
| --- | --- | --- |
| 1 | - | Write CMD = ENC |
| 2 | CAN_READ, before each byte | Read nonce, 16 x 1 byte |
| 3 | CAN_WRITE, before each block | Write associated data, blocks of 16 bytes |
| 4 | CAN_WRITE | Write CMD = END |
| 5a | CAN_READ, before each block | Read keystream, as many bytes as the text block |
| 5b | CAN_WRITE | Write **plaintext** block, up to 16 bytes |
| 6 | CAN_WRITE | Write CMD = END |
| 7 | CAN_READ | Read tag, 16 bytes |

Ciphertext = plaintext XOR keystream, formed by the host. Repeat 5a and 5b for each block. The last block may be shorter. Associated data and text may be empty. The chip adds the padding.

### 7.7 DEC sequence

| Step | Wait for | Access |
| --- | --- | --- |
| 1 | - | Write CMD = DEC |
| 2 | CAN_WRITE | Write nonce, 16 bytes |
| 3 to 6 | As ENC | As ENC, but write **ciphertext** in 5b |
| 7 | CAN_WRITE | Write tag, 16 bytes |
| 8 | ACTIVE = 0 | Read TAG_OK |

**CAUTION: the host receives the text before the tag is checked. Discard the text if TAG_OK = 0.**

### 7.8 Interrupt IRQ_P

If CMD.IRQ was set in the start command, IRQ_P is low while any of these is true:

- CAN_READ = 1 or CAN_WRITE = 1
- The operation has ended, also if it was refused or stopped

IRQ_P is released during a transfer to Paddock. After the end of an operation, reading STATUS releases it.

### 7.9 Error conditions

These stop and erase the operation, and ACTIVE goes to 0:

- DATA written while CAN_WRITE = 0, or read while CAN_READ = 0
- A start command during an operation, or END at the wrong place
- Generator alarm while random bits are in use

Key slots are kept, except a slot that was being filled, which is then empty. If ACTIVE = 0 during a wait, start the operation again.

### 7.10 Test vector

```text
Key               000102030405060708090a0b0c0d0e0f
Nonce             101112131415161718191a1b1c1d1e1f
Associated data   626f78                              "box"
Plaintext         7069742073746f70                    "pit stop"
Ciphertext        20aca11302afacca
Tag               7330a6117a2aa51dfa5773610b79f85c
```

Check it with KEY host and DEC, because ENC makes its own nonce.

### 7.11 RANDOM sequence

| Step | Wait for | Access |
| --- | --- | --- |
| 1 | - | Write CMD = 0x44, or 0x64 with IRQ_P |
| 2 | CAN_READ, before each 8 bytes | Read DATA, up to 8 bytes |
| 3 | CAN_READ, once more after the last read | None. It shows that the last read was good |
| 4 | - | Write CMD = STOP |

Repeat step 2 for as many bytes as needed. The bytes come in groups of 8. After a read of fewer, the next one may only take the rest of the group.

**CAUTION: if the operation stops during a read, for example by an alarm, the remaining bytes read as 0x00. If ACTIVE becomes 0 in step 2 or 3, discard the last read.** ACTIVE = 1 alone does not show that a read was good, because it can stay 1 for a moment after the stop.

```text
RANDOM       XOF128(80 bytes from the generator)                       32 bytes, then again
```

Each 32 bytes come from 640 new random bits. Key slots are neither used nor changed. Up to 32 bytes are made in advance and wait for the host. After an alarm, start again when ALARM is 0.

## 8. Security notes

- No command, register or pin gives out a stored key. The host knows every key it has loaded itself.
- Software with access to the bus can use, erase and replace keys.
- No protection against power analysis, probing, or faults from clock and supply.
- The quality of the random data must be confirmed on silicon. Conditioned bytes look perfect also when the racers are weak, so judge the racers by RAW and LAP.
- The RTL passes the official test vectors for AEAD128, and for XOF128 with messages up to 32 bytes.

## 9. Physical data

| Parameter | Value |
| --- | --- |
| Tiles | 2x2 |
| Fill | 83.7% |
| Paddock, cell area after synthesis | 31,800 µm² |

## 10. Related documents

| Document | Content |
| --- | --- |
| [Architecture](design/architecture_randprix.md) | Behaviour of the generator |
| [Paddock](design/architecture_paddock.md) | Design of the crypto device, layout settings |
| `test/lib/paddock_host.py` | Example driver of Paddock |
