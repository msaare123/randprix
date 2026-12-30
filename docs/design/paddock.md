# Paddock: Ascon core and key slots

Paddock conditions the random bits of the generator with Ascon: into bytes for the host, or into keys that never leave the chip. It also encrypts with these keys. It has one Ascon core and two equal key slots. At a race, the paddock is the closed area where the teams keep their cars, and the word sounds like "padlock". The top module is `tt_um_msaare123_randprix`.

The host sees two separate I2C devices that share one I2C core:

| Device | Address | Job |
| --- | --- | --- |
| Generator | `{5'b01010, ui_in[1:0]}`, 0x28 to 0x2B | Random numbers as they come from the racers, see the [architecture](edge-racing-trng-architecture.md) |
| Paddock | `{5'b01011, ui_in[1:0]}`, 0x2C to 0x2F | Conditioned random numbers, keys, encryption, MAC |

**Priorities:** security first, then size, then speed.

- Never save area by removing a security check: tag check, key types, erasing the state and slots, or fresh nonces.
- Choose the smaller circuit when both are equally secure, even if it is slower.
- Move work to the driver only if it reveals nothing the host does not already get.

`pd_core` contains `pd_ctrl` for registers and control, `pd_ascon`, and the two slots.

## Registers and commands

| Address | Name | Access | Contents |
| --- | --- | --- | --- |
| 0 | CMD | W | Command, see below. Reads 0 |
| 1 | STATUS | R | [0] operation active, [1] the last `DEC` had the right tag, [2] DATA can be read, [3] DATA can be written, [5:4] slot 1 and 0 hold a key, [7:6] that key is a parent |
| 2 | DATA | RW | All bytes to and from the operation. Reads 0 without a byte |
| 3 | ID | R | 0xE8 |

Only the two lowest bits of the pointer count, and it stays where it is. So a long read or write goes to one register.

CMD: [2:0] code, [3] slot, [4] type of a new key, 1 = parent, [5] use the IRQ pin for this operation, [6] with `KEY`, random: `RANDOM`, a stream for the host instead of a key.

| Command | Code | Starts only if | The host then |
| --- | --- | --- | --- |
| STOP | 0 | - | Waits until STATUS[0] is 0 |
| ZERO | 1 | - | The same. The slot is 0 and empty |
| END | 2 | - | Closes the associated data, and later the text |
| DERIVE | 3 | The other slot holds a parent key, this one does not | Writes 8 bytes of `id` when STATUS[3] is 1. About 3.4 ms |
| KEY, random | 4 | This slot holds no parent key | Waits until STATUS[0] is 0, then checks that the slot holds a key. About 6 ms if the bits come fast |
| RANDOM | 4, with bit 6 | - | Reads 8 bytes each time STATUS[2] is 1, as long as it likes, then `STOP`. The slots do not change |
| KEY, host | 5 | This slot holds no parent key | Writes 16 bytes |
| ENC | 6 | The slot holds a data key | Reads 16 bytes of nonce, writes the associated data, END, text, END, reads 16 bytes of tag |
| DEC | 7 | The slot holds a data key | Writes 16 bytes of nonce, associated data, END, text, END, 16 bytes of tag. Then checks STATUS[1] |

New keys, as in `model/paddock.py`:

```text
random   = XOF128(512 fresh bits)                                  // 64 bytes
derived  = XOF128(8 bytes 0x00 or 0xFF for data or parent, parent key, id)  // 32 bytes
RANDOM   = XOF128(640 fresh bits), 32 bytes, again and again                // 80 bytes
```

The three lengths are fixed and different, so no two of these can come from the same message, and no further tags are needed. Another use of XOF needs another length or a tag.

- `ENC` with associated data and no text gives a MAC. No command of its own is needed.
- XOF adds no randomness. A derived key is only as secret as its parent, so the first secret comes from the generator or the host.
- The same parent, type and `id` always give the same key.

### Key types

The type is chosen when the slot is filled and cannot be changed afterwards. A data key is only for `ENC` and `DEC`, a parent key only for `DERIVE`. A parent key cannot be refilled before `ZERO` or a chip reset, which erase the key and its type together.

The type is part of the `DERIVE` input. Without that, the host could derive the same key once as a parent and once as a data key.

### Conditioned random numbers

`RANDOM` is `KEY` with another destination. The host chooses its random numbers by the device that it reads:

| | Generator, DATA | Paddock, `RANDOM` |
| --- | --- | --- |
| Contents | XOR of the racers, health-tested, not hashed | Ascon-XOF128 of the same kind of bits |
| Speed | At least 12.5 kB/s | About 2.4 kB/s |

- **Every 32 bytes are an XOF of their own,** from 640 bits that are used for nothing else. The state is erased after each block. If each bit has the assumed 0.5 bit of entropy, 320 bits go in for 256 bits out, the 64 bits of margin that NIST SP 800-90C asks for full entropy.
- **The next block starts by itself** as soon as the last one has left the core. Its last byte may still wait for the host. Up to 32 bytes are made in advance, so the host sends `STOP` when it has enough.
- **Ascon does one thing at a time.** The host sends `STOP` before it uses a key. Both random streams can run together, but DATA of the generator then gets only the bits that Paddock leaves.
- **Bit 6 with any other start command is refused.** Otherwise the output of `DERIVE` could go to the host.
- An alarm ends the stream. It does not start again by itself. In a read that is going on, the remaining bytes are 0x00, so the host waits for STATUS[2] once more after its last read before it trusts it.

NIST lists Ascon-XOF128 as a vetted conditioning function on its page [SP 800-90 Updates](https://csrc.nist.gov/projects/random-bit-generation/sp-800-90-updates). That says nothing about the bits that go in: their entropy has not been measured on silicon, and the chip is not validated.

### Interrupt and host rules

IRQ: with bit 5 in the start command, the pin is low as long as the chip waits for the host. That means STATUS[2] or STATUS[3] is 1, or the operation has ended, also when it was refused or stopped.

- It is a level, so the host cannot miss it. It pauses during a transfer to Paddock.
- After the pin goes low, one read of STATUS tells the reason. After the end, that read also releases the pin.
- Each start decides again, for its own operation only.

Rules for the host:

- Before each block of 16 bytes, before END and before the tag it waits for STATUS[2] or STATUS[3]. Inside a block no wait is needed, at 100 and 400 kHz. The nonce of `ENC` needs one before each byte, because its bits come from the racers, and `RANDOM` one before each 8 bytes.
- For each block of text it first reads as many bytes of keystream as the block has, then writes the text.
- **Anything that does not fit stops the operation:** a byte too many or too early, a read without a byte, a start in the middle, an END at the wrong place, or an alarm while random bits are in use. The Ascon state is erased, and STATUS[0] goes to 0. The slots stay, except one that was just being filled. There are no error flags.
- A start that is not allowed does nothing, and STATUS[0] stays 0. It clears STATUS[1], so an old result never looks like the answer to it.

`test/lib/paddock_host.py` is a driver that follows these rules.

## Shared I2C core

- `i2c_slave` has a list of addresses as a parameter, and one pair of byte streams per device: 0 = generator at `01010xx`, 1 = Paddock at `01011xx`. The pins give the low two bits of both.
- `i2c_slave` handles the bus and connects the device that is addressed. It knows nothing about their contents.
- Each device has its own register pointer, ID, status and interrupt bits. Two host drivers can then take turns without disturbing each other.
- Each has its own open-drain IRQ pin: `uio[0]` for the generator, `uio[3]` for Paddock. A board short of pins can wire them together, and the host then reads both devices to find the source.

## Sharing the random bits

A router after the combiner sends each bit either to the TRNG output or to the crypto device, never to both. A bit used for a key can therefore never be read from DATA.

The crypto device goes first when it needs bits. Collecting 512 bits takes about 5 ms at 110 kbit/s. TRNG bytes are not valid during that time, and the existing `valid` and `underflow` flags already report it.

TRNG DATA does not pass through Ascon. The core is then free between commands, and the host can still get the bits as they are. `RANDOM` gives the conditioned ones.

## Ascon core

`pd_ascon` is a complete Ascon-AEAD128 and Ascon-XOF128. It adds the start values, the key, the separator, the padding, the tag and the erasing, so that `KEY`, `DERIVE`, `ENC` and `DEC` share one sequence and nothing around it repeats Ascon logic. Inside it, `pd_ascon_perm` holds the state and the permutation. The block outside only decides what may run and where the bits come from.

| Stream, one bit per beat | Carries |
| --- | --- |
| Command | Encrypt, decrypt, XOF, fill the slot, and stop |
| Data in | Nonce, associated data, text, and for `DEC` the tag. An end beat closes the associated data and the text |
| Data out | Text or keystream, tag, and XOF output for `RANDOM`. Never bits for the slot |

The key slot is one more shift register that moves with the beats of the core. A stop ends any operation, but not before the running permutation is done and the slot is back in its place. The state is erased after every operation and every stop.

| | `pd_ascon_perm` | `pd_ascon`, complete |
| --- | --- | --- |
| Contents | Permutation, words | AEAD128 and XOF128 |
| Cell area after synthesis | 16,800 µm² | 19,100 µm² |
| Clocks for 12 rounds | 23,500 | 23,500 |
| Clocks for 8 rounds | 15,600 | 15,600 |

- **Latches instead of flip-flops.** A flip-flop takes 49 µm², a latch with reset 27 µm². A group of four bits has one spare latch, and its bits move one after another, so a shift takes five clocks. Neighbours never open together, so the latches need hardly any delay cells for hold time.
- **Half the buffer.** The linear layer needs 32 bits of buffer for a row instead of 64, because rows 1 and 4 start 25 bits later.
- **Two buffers,** for two rows at once. A permutation then takes 37% less time than with one.
- **Group size.** Groups of 4, 6 and 8 bits give the same area within 2%. Four is the fastest.
- **It stands still when idle.** No gated clock runs then.

For comparison, two public cores with a simple synthesis in the same library: the permutation and state alone of [ttsky26c-ascon](https://github.com/pranavUl/ttsky26c-ascon) take 33,500 µm², and the complete [ascon-verilog](https://github.com/rprimas/ascon-verilog) 84,700 µm². Both are much faster, but too large here.

## Speed

Security and size come before speed. One 16-byte block of Ascon-AEAD128 needs 8 rounds, or 15,600 clocks (0.31 ms). Sending 16 bytes at 400 kHz takes 0.36 ms, and the host also reads 16 bytes of keystream, so the bus takes most of the time.

The core is busy for 0.31 ms after each block. A byte arrives every 22.5 µs at 400 kHz and every 90 µs at 100 kHz, so at both speeds the host sends one block at a time and waits for STATUS[2] or STATUS[3].

## No data buffers

The Ascon state is the buffer. Only the byte register of the I2C block is needed. The tests of `pd_ascon` confirm it for both directions.

- **`ENC` and `DEC` work the same way for the host.** It first looks at the 16 bytes of keystream, then writes the text, and calculates `output = keystream ^ text` itself. `ENC` XORs the text into the state, `DEC` replaces the state with it.
- This reveals nothing new, because the host gets both plaintext and ciphertext anyway.
- For the last block the host may look at fewer bytes. A block that is exactly full is followed by an empty one.
- **Nonce:** random bits go straight into the state. The host reads them before the first permutation.
- **Tag:** `ENC` sends `state ^ key` bit by bit. `DEC` compares bit by bit with what the host sends and keeps one mismatch flag.
- **`KEY`:** the result goes from the state straight into the slot. That of `RANDOM` goes to the host, byte by byte.
- `pd_ctrl` keeps each byte of the nonce for the host after it has gone into the core. The next one is made when the host has read it.

### What the driver does

One driver function, `decrypt()`, hides all of this from the application:

1. For each block: wait for STATUS[2], read the keystream, write the ciphertext, XOR the two in memory.
2. Send the tag and read the result.
3. Return the plaintext only if the tag is correct. Otherwise erase it and return an error.
4. Erase the keystream from memory in both cases.

`encrypt()` works the same way, but reads the tag at the end. It also returns the nonce that the chip made.

## Area in 2x2

A complete layout of the chip, with two racers, the generator and `pd_core`, made with the settings below:

| Fill after layout | Errors in design rules and netlist | Worst setup slack | Worst hold slack |
| --- | --- | --- | --- |
| 83.7% | 0 | 5.5 ns | 0.11 ns |

- `pd_core` takes 31,800 µm² after synthesis, of which `pd_ascon` is 19,100.
- The limit is placement, not routing. Slots are easy to route, because their wires are short. Other logic of the same area can fail earlier.
- Five gate-level tests of Paddock pass on this layout: test vector at two addresses, random key, `RANDOM` and timing. The other gate-level tests and the precheck have not been run on it.

### Layout settings it needs

They are in `src/config_randprix.json`:

1. **`CTS_ROOT_BUFFER` = `sg13cmos5l_buf_4`.** The tools put a clock tree on every gated clock. The default `buf_16` makes these trees much larger.
2. **`PNR_SDC_FILE` and `SIGNOFF_SDC_FILE` = `src/latches.sdc`**, the timing rules for the latches. Without them, all latches count as open together and their delays add up in a ring.
3. **`PL_TARGET_DENSITY_PCT`** of 78. A higher value packs the cells closer at first. The delay cells and the clock tree come later and then find no place near by: with 86 this layout does not finish. With 82 it gets past that step as well, but needs more wire.

## Rules

1. No register, command, debug pin or mode can read a slot. Output of XOF goes to the host only in `RANDOM`, which uses no slot.
2. `KEY` from the generator and `RANDOM` work only in RUN mode. An alarm while they run erases the result. An alarm later does not erase finished keys.
3. One healthy racer is enough for a random key: 512 bits at the assumed 0.5 bit each still give 256 bits of entropy.
4. The chip makes the nonce for `ENC` from fresh random bits. The host cannot choose it.
5. The chip checks the `DEC` tag itself. It has no room to hold the data back, so the host must discard the data if the tag is wrong.
6. Ascon hides weak sources, so entropy is always judged from RAW and LAP of the generator.
7. The Ascon state is erased after every command, and after every block of `RANDOM`.
8. A slot is not usable until its command has finished. STATUS shows for each slot whether it is full, and the type.
9. The core and the slots stand still when unused.

## Limits

- The chip has no permanent key storage. Keys are lost at power-off, reset, or when another Tiny Tapeout design is selected. What must last is one parent secret, stored by the host.
- Anyone who knows the parent secret can derive the same keys in software. Only the trusted boot code may see it.
- No key is built into the layout. It would be the same in every chip and public.
- Software that can use the bus can use the keys, erase them, or fill an erased slot with its own key. It cannot read them.
- No protection against power analysis or fault attacks. Data on the I2C wires is readable, including a key sent by the host.
- For demonstration, not for real keys.
