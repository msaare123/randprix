# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""I2C address, registers and bits of the generator, as in docs/datasheet.md."""
from enum import IntEnum, IntFlag

ADDRESS = 0x28          # The address pins give the two lowest bits
ID_VALUE = 0xE7
TMAX_RESET = 200


class Reg(IntEnum):
    CTRL = 0x00
    STATUS = 0x01
    DATA = 0x02
    CAL = 0x03
    ENABLE = 0x04
    FAIL = 0x0A
    TMAX = 0x0B
    MINLAPS = 0x0D
    ID = 0x0F
    TRIM_STEP = 0x10
    TRIM_CHOICE_A = 0x11
    TRIM_CHOICE_B = 0x12
    MANUAL = 0x13
    LOCK = 0x17
    CONFIG = 0x18
    SPREAD = 0x19
    IRQ = 0x1A
    IRQ_EN = 0x1B
    LEVEL = 0x1C
    LAPTIME = 0x1D


class Mode(IntEnum):
    """CTRL[1:0]"""
    IDLE = 0
    RUN = 1
    RAW = 2
    LAP = 3


class Ctrl(IntFlag):
    """The other bits of CTRL, next to select()"""
    AUTO_CAL = 0x10
    TRIM_DIR = 0x40


class Status(IntFlag):
    """The low bits of STATUS, next to usable()"""
    VALID = 0x01
    CAL_NEEDED = 0x02
    ALARM = 0x04
    UNDERFLOW = 0x08


class Irq(IntFlag):
    """IRQ and IRQ_EN"""
    RACER = 0x01
    SPREAD = 0x02
    ALARM = 0x04
    CAL_DONE = 0x08


IRQ_EN_RESET = Irq.RACER | Irq.ALARM


def select(racer):
    """CTRL.SEL"""
    return racer << 2


def usable(racers):
    """STATUS.USABLE, from one bit per racer"""
    return racers << 4
