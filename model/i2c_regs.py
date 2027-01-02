# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Bit-exact reference for the RTL block `gp_i2c_regs`: the register map, byte by byte.

  begin   a transfer starts: the next written byte is the register pointer
  write   one written byte
  read    one byte to send
  update  call it after changing `state`, the levels from the other blocks

Commands to other blocks are collected in `commands`. A trim command also
changes the trim in use, as the channel does.
"""
from dataclasses import dataclass, field

from model.params import PARAMS
from model.trim_dec import limit

TRIM = PARAMS["trim"]
IDLE, RUN, RAW, LAP = range(4)
TMAX = PARAMS["race"]["timeout_clocks"] // 4
IRQ_FAIL, IRQ_WARNING, IRQ_ALARM, IRQ_DONE = 1, 2, 4, 8


@dataclass
class State:
    """Levels from the other blocks. One bit per racer where it says racers."""
    usable: int = 0         # Racers
    health_fail: int = 0    # Racers
    tune_fail: int = 0      # Racers
    spread_warning: int = 0     # Racers
    spread_fail: int = 0    # Racers
    cal_pending: int = 0    # Racers
    alarm: int = 0
    level: int = 0          # Bytes in the buffer
    lap_time: int = 0       # Of the selected racer
    trim: list = field(default_factory=lambda: [(0, 0, 0)] * 4)


class Regs:
    def __init__(self, n_racers=3, min_usable=PARAMS["output"]["min_usable"]):
        self.n, self.all = n_racers, (1 << n_racers) - 1
        self.config = n_racers | min_usable << 3
        self.state, self.old = State(), State(alarm=1)
        self.mode = self.sel = self.auto_cal = self.pol = 0
        self.enable, self.tmax, self.min_laps = self.all, TMAX, 0
        self.manual = self.lock = self.underflow = 0
        self.irq, self.irq_en = 0, IRQ_FAIL | IRQ_ALARM
        self.pointer, self.first = 0, True
        self.commands = []

    @property
    def irq_pin(self):
        return int(bool(self.irq & self.irq_en))

    def begin(self):
        self.first = True

    def update(self):
        new, old = self.state, self.old
        flags = "health_fail", "tune_fail", "spread_fail"
        # A calibration that fails again has its flag set already
        done = old.cal_pending & ~new.cal_pending
        if any(getattr(new, f) & ~getattr(old, f) for f in flags) or done & new.tune_fail:
            self.irq |= IRQ_FAIL
        if new.spread_warning & ~old.spread_warning:
            self.irq |= IRQ_WARNING
        if new.alarm and not old.alarm:
            self.irq |= IRQ_ALARM
        if old.cal_pending and not new.cal_pending:
            self.irq |= IRQ_DONE
        self.old = State(**vars(new))

    def _next(self):
        # DATA stays, so that a long read streams. So does the end of the map
        if self.pointer not in (0x02, 0x1F):
            self.pointer += 1

    def read(self, random=None):
        """The next byte. random is the oldest byte of the buffer, if it has one."""
        address = self.pointer
        self._next()
        if address == 0x02:
            self.underflow |= random is None
            return random or 0
        value = self.peek(address, random is not None)
        if address == 0x01:
            self.underflow = 0
        return value

    def peek(self, address, valid=False):
        s, built = self.state, self.sel < self.n
        coarse, medium, choice = s.trim[self.sel] if built else (0, 0, 0)
        failed = s.health_fail | s.tune_fail | s.spread_fail | s.spread_warning
        return {
            0x00: self.mode | self.sel << 2 | self.auto_cal << 4 | self.pol << 6,
            0x01: valid | bool(failed) << 1 | s.alarm << 2 | self.underflow << 3 | s.usable << 4,
            0x03: s.cal_pending,
            0x04: self.enable,
            0x0A: s.health_fail | s.tune_fail << 4,
            0x0B: self.tmax, 0x0D: self.min_laps, 0x0F: 0xE7,
            0x10: coarse & 15 | (medium & 15) << 4, 0x11: choice & 0xFF, 0x12: choice >> 8,
            0x13: self.manual >> self.sel & 1,
            0x17: self.lock, 0x18: self.config,
            0x19: s.spread_warning | s.spread_fail << 4,
            0x1A: self.irq, 0x1B: self.irq_en, 0x1C: s.level, 0x1D: s.lap_time,
        }.get(address, 0)

    def write(self, byte):
        if self.first:
            self.first = False
            self.pointer = min(byte, 0x1F)      # Nothing is mapped at the end
            return
        address = self.pointer
        self._next()
        racer = 1 << self.sel & self.all        # 0 if the selected one is not built
        if address == 0x00:
            if byte & 3 in (IDLE, RUN) or not self.lock:
                self.mode = byte & 3
            self.sel = byte >> 2 & 3
            if not self.lock:
                self.auto_cal, self.pol = byte >> 4 & 1, byte >> 6 & 1
        elif address == 0x03 and byte & self.all:
            self.commands.append(("cal", byte & self.all, byte >> 4 & 1))
        elif address == 0x17 and byte & 1 and not self.lock:
            self.lock, self.mode, self.auto_cal, self.manual = 1, IDLE, 1, 0
            self.enable, self.tmax = self.all, TMAX
            self.commands.append(("cal", self.all, 1))
        elif address == 0x1A:
            self.irq &= ~byte
        elif address == 0x1B:
            self.irq_en = byte & 15
        elif self.lock:
            pass
        elif address == 0x04:
            self.enable = byte & self.all
        elif address == 0x0B:
            self.tmax = byte
        elif address == 0x0D:
            self.min_laps = byte & 3
        elif address in (0x10, 0x11, 0x12) and self.manual & racer:
            self._trim(address, byte)
        elif address == 0x13:
            self.manual = self.manual & ~racer | (racer if byte & 1 else 0)

    def _trim(self, address, byte):
        def signed(x):
            return x - 16 if x & 8 else x
        coarse, medium, choice = self.state.trim[self.sel]
        if address == 0x10:
            coarse = limit(signed(byte & 15), TRIM["coarse_max"])
            medium = limit(signed(byte >> 4), TRIM["medium_max"])
        elif address == 0x11:
            choice = choice & 0xFF00 | byte
        else:
            choice = choice & 0x00FF | byte << 8
        self.state.trim[self.sel] = coarse, medium, choice
        self.commands.append(("trim", self.sel, (coarse, medium, choice)))
