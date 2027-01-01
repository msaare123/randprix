## How it works

Randprix is a true random number generator. In each racer, two edges chase each other around a ring oscillator until noise lets one catch the other. The number of laps gives a random bit. The bits of three racers are combined with XOR. The chip calibrates its racers itself and tests them all the time. It is an I2C device at address 0x28.

`docs/datasheet.md` in the project repository describes all pins and registers.

## How to test

Apply a 50 MHz clock, hold `ui_in` at 0 and release reset. Then, over I2C:

1. Read register 0x0F of address 0x28. It gives 0xE7.
2. Write 0x01 to register 0x17. The racers are calibrated.
3. Read register 0x03 until it is 0, then write 0x01 to register 0x00.
4. Read random bytes from register 0x02 when `uo_out[4]` is 1.

## External hardware

An I2C host, and pull-ups on SCL (`uio[2]`), SDA (`uio[1]`) and the interrupt pin if it is used (`uio[0]`).
