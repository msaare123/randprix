<div align="center">

# Randprix

**A chip that races two signals around a ring until noise picks the winner.**

True random numbers and Ascon encryption over I2C, for Tiny Tapeout TTIHP27a

[Datasheet](docs/datasheet.md) · [How it works](docs/design/architecture_randprix.md) · [Paddock](docs/design/architecture_paddock.md) · [Run the tests](#run-the-tests)

<img src="docs/design/drawings/chip-layout.svg" alt="Layout of the chip: two racers among the coloured logic blocks, and one racer enlarged" width="100%">

</div>

## Two devices on one bus

| | Generator, 0x28 | Paddock, 0x2C |
| --- | --- | --- |
| **Job** | Makes true random bytes | Conditions them with Ascon, for the host or as keys. Encrypts and decrypts |
| **Built from** | Two racers, combined with XOR | One Ascon core and two key slots |
| **Looks after itself** | Calibrates its racers, tests them all the time and repairs them after a failure | Makes a fresh nonce for every encryption |
| **Keeps safe** | Gives no output unless a racer is healthy | Keys can never be read by the host |

The host chooses its random bytes by the device it reads. The generator gives them as the racers make them, tested but not hashed. Paddock hashes 640 of these bits with Ascon-XOF128 into every 32 bytes, slower but ready to use. Its keys come from the generator in the same way, from the host, or from another key.

## How a race makes a random bit

![Edge 1 gains on edge 2 until the two cancel](docs/design/drawings/race-snapshots.svg)

Two edges start half a ring apart. One is slightly faster, so it gains on the other until both cancel and the ring stops. Thermal noise moves that moment by several laps, so nobody can predict the lap count. One bit of the count is the random bit.

The chip trims each ring until the two edges are nearly equal. Races are then long enough for noise to decide them.

## At a glance

| | |
| --- | --- |
| Process | IHP SG13CMOS5L, 130 nm, 2x2 tiles |
| Clock | 50 MHz |
| Interface | I2C, 100 and 400 kHz, and one interrupt pin per device |
| Random bits | At least 100 kbit/s on a typical chip, or about 19 kbit/s conditioned |
| Encryption | About 100 kbit/s at 400 kHz |
| Status | Simulated and laid out. No silicon has been measured yet |

## Hook it up

On the Tiny Tapeout demo board with the RP2350, the I2C lines already reach the microcontroller. The board has no pull-ups on them, so plug two resistors into the bidirectional Pmod connector:

| Pmod pin | Signal | RP2350 | Add |
| --- | --- | --- | --- |
| 1 | `uio[0]`, interrupt of the generator | GPIO 25 | |
| 2 | `uio[1]`, SDA | GPIO 26 | 4.7 kΩ to pin 6 |
| 3 | `uio[2]`, SCL | GPIO 27 | 4.7 kΩ to pin 6 |
| 4 | `uio[3]`, interrupt of Paddock | GPIO 28 | |
| 5 | GND | | |
| 6 | 3.3 V | | |

Set all input switches to off, which selects address 0x28. In MicroPython the bus is `I2C(1, sda=Pin(26), scl=Pin(27), freq=100_000)`. For a first try without resistors, use `freq=20_000`: the pull-ups inside the RP2350 are weak, but MicroPython turns them on. Another host can use the same Pmod pins at 3.3 V.

The [datasheet](docs/datasheet.md#31-demo-board) has the other pins and the clock.

## First random bytes

With a 50 MHz clock and `ui_in` at 0, talk to address 0x28:

| Step | Register | |
| --- | --- | --- |
| 1 | Read 0x0F | Gives 0xE7, the ID |
| 2 | Write 0x01 to 0x17 | Locks the settings and calibrates the racers |
| 3 | Read 0x03 until it is 0 | Calibration is done |
| 4 | Write 0x01 to 0x00 | Starts the output |
| 5 | Read 0x02 when `uo_out[4]` is 1 | A random byte |

The [datasheet](docs/datasheet.md) has all registers, and the sequences for encryption.

## Documents

| | |
| --- | --- |
| [Datasheet](docs/datasheet.md) | Pins, registers and how to use the chip |
| [Architecture](docs/design/architecture_randprix.md) | How the generator works, and why |
| [Paddock](docs/design/architecture_paddock.md) | The crypto device and its security rules |
| [SPICE results](docs/design/racer-spice-results.md) | What the ring does in simulation |
| [Tests](test/README.md) and [proofs](formal/README.md) | How the design is checked |
| [Verilog style](docs/verilog-style.md) | Rules for the code |

## Run the tests

You need Python 3.11, Verilator 5.036 or newer, yosys and ngspice 47.

```sh
python3.11 -m venv .venv
. .venv/bin/activate
pip install -r test/requirements.txt
spice/setup.sh          # Once: fetches the PDK and compiles the transistor model
make test
```

This runs everything but the gate-level test and the long SPICE runs. For one suite, add its name:

| Command | Tests |
| --- | --- |
| `make test model` | The Python models |
| `make test spice` | The ring in ngspice, quick set |
| `make test formal` | Proofs of the control logic |
| `make test blocks` | Each Verilog block |
| `make test top` | The whole chip |
| `make test vectors` | All official Ascon vectors |

`make lint` checks the Verilog style, and `make fmt` aligns the code.

## Licence

Copyright 2026 msaare123. Apache License 2.0, see [LICENSE](LICENSE).
