# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""The register map against the numbers in the datasheet."""
import pytest

from model.i2c_regs import Regs


def write(regs, address, *data):
    regs.begin()
    for byte in (address, *data):
        regs.write(byte)


def read(regs, address, n=1, random=None):
    write(regs, address)
    regs.begin()
    data = [regs.read(random) for _ in range(n)]
    return data if n > 1 else data[0]


@pytest.mark.parametrize("n", [1, 2, 3, 4])
def test_reset_values(n):
    regs = Regs(n)
    want = {0x04: (1 << n) - 1, 0x0B: 200, 0x0F: 0xE7, 0x18: n | 1 << 3, 0x1B: 0x05}
    for address in range(0x20):
        if address != 0x02:
            assert read(regs, address) == want.get(address, 0), hex(address)
    regs.update()
    assert regs.irq == 0 and regs.irq_pin == 0


def test_pointer():
    regs = Regs(2)
    assert read(regs, 0x0A, 6) == [0, 200, 0, 0, 0, 0xE7]
    assert read(regs, 0x02, 3, random=0x5A) == [0x5A] * 3       # DATA streams
    assert read(regs, 0x4F) == 0 and read(regs, 0xFF, 3) == [0] * 3
    write(regs, 0x0B, 7, 0xFF, 2)
    assert read(regs, 0x0B, 3) == [7, 0, 2]


def test_underflow_stays_until_status_is_read():
    regs = Regs(2)
    assert read(regs, 0x02) == 0
    assert read(regs, 0x02, random=0x11) == 0x11
    assert read(regs, 0x01) == 0x08 and read(regs, 0x01) == 0x00
    assert read(regs, 0x01, random=0x11) == 0x01


def test_no_register_shows_a_measurement():
    regs = Regs(2)
    assert read(regs, 0x05, 5) == [0] * 5 and read(regs, 0x0C) == 0 and read(regs, 0x14, 3) == [0] * 3
    write(regs, 0x13, 0x03)                         # Only bit 0 exists
    assert read(regs, 0x13) == 1 and regs.commands == []


def test_manual_trim():
    regs = Regs(2)
    write(regs, 0x10, 0x21, 1, 2)
    assert regs.commands == []                      # Not in manual mode
    write(regs, 0x00, 0x04)                         # Racer 1
    write(regs, 0x13, 0x01)
    write(regs, 0x10, 0x7F, 0x34, 0x12)             # Medium 7 is limited to 3
    assert regs.commands[-1] == ("trim", 1, (-1, 3, 0x1234))
    assert read(regs, 0x10, 3) == [0x3F, 0x34, 0x12]
    write(regs, 0x10, 0x88)
    assert read(regs, 0x10) == 0xDC                 # -3 and -4
    write(regs, 0x00, 0x0C)                         # Racer 3 is not built
    write(regs, 0x13, 0x03)
    write(regs, 0x10, 0x11)
    assert read(regs, 0x10, 4) == [0] * 4 and regs.manual == 2


def test_interrupts():
    regs = Regs(2)
    s = regs.state
    s.health_fail = 1
    regs.update()
    assert regs.irq == 1 and regs.irq_pin and read(regs, 0x0A) == 0x01 and read(regs, 0x01) == 2
    write(regs, 0x1A, 0x01)
    regs.update()
    assert regs.irq == 0                            # An event, not a condition
    s.spread_fail = 2                               # The other racer
    regs.update()
    assert regs.irq == 1 and read(regs, 0x19) == 0x20
    write(regs, 0x1A, 0xFF)
    s.spread_warning = 1
    regs.update()
    assert regs.irq == 2
    s.alarm = 1
    regs.update()
    assert regs.irq == 6
    # A calibration that fails twice reports it twice
    for _ in range(2):
        write(regs, 0x1A, 0xFF)
        s.cal_pending = 3
        regs.update()
        assert read(regs, 0x03) == 3 and regs.irq == 0
        s.cal_pending, s.tune_fail = 2, 1
        regs.update()
        assert regs.irq == 1
        s.cal_pending = 0
        regs.update()
        assert regs.irq == 9


def test_alarm_during_reset_is_no_event():
    regs = Regs(2)
    regs.state.alarm = 1
    regs.update()
    assert regs.irq == 0 and read(regs, 0x01) == 4


def test_lock():
    regs = Regs(2)
    write(regs, 0x00, 0xC2)
    write(regs, 0x04, 1)
    write(regs, 0x0B, 9)
    write(regs, 0x0D, 2)
    write(regs, 0x13, 1)
    write(regs, 0x17, 0)
    assert not regs.lock
    write(regs, 0x17, 1)
    # IDLE, AUTO_CAL on, trim direction kept
    assert read(regs, 0x00) == 0x50 and regs.commands == [("cal", 3, 1)]
    before = [read(regs, a) for a in (0x04, 0x0B, 0x0D, 0x10, 0x11, 0x12, 0x13, 0x17)]
    assert before == [3, 200, 2, 0, 0, 0, 0, 1]
    for address in (0x04, 0x0B, 0x0D, 0x10, 0x11, 0x12, 0x13, 0x17):
        write(regs, address, 0x02 if address == 0x17 else 0x01)
    assert [read(regs, a) for a in (0x04, 0x0B, 0x0D, 0x10, 0x11, 0x12, 0x13, 0x17)] == before
    write(regs, 0x00, 0x85)                         # RUN and racer 1; the rest stays
    assert read(regs, 0x00) == 0x55
    for raw in (0x02, 0x03):
        write(regs, 0x00, raw)
        assert read(regs, 0x00) == 0x51
    write(regs, 0x03, 0x12)
    assert regs.commands[1:] == [("cal", 2, 1)]
    write(regs, 0x1B, 0x0F)
    assert read(regs, 0x1B) == 0x0F


def test_level_and_lap_time():
    regs = Regs(4)
    regs.state.level, regs.state.lap_time = 16, 104
    assert read(regs, 0x1C, 2) == [16, 104]
    write(regs, 0x1C, 0, 0)                         # Read only
    assert read(regs, 0x1C, 2) == [16, 104]
