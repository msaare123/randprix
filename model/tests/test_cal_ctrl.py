# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""cal_ctrl must follow "Rules", "Automatic recalibration" and "Threat model"."""
from model.cal_ctrl import ASK, IDLE, OPENING, SEARCH, CalCtrl, Inputs


class World:
    """Two racers whose gates answer as the real ones do."""

    def __init__(self, **levels):
        self.ctrl = CalCtrl(2)
        self.x = Inputs(enable=[1, 1], manual=[0, 0], is_open=[0, 0], health_fail=[0, 0],
                        spread_fail=[0, 0], tune_fail=[0, 0], **levels)
        self.searches = []

    def step(self, **once):
        x = self.x
        for name, value in once.items():
            setattr(x, name, value)
        out = self.ctrl.step(x)
        x.request, x.taken, x.verdict = (), 0, None
        for r in range(2):
            if out.accept[r]:
                x.health_fail[r] = x.spread_fail[r] = x.tune_fail[r] = 0
            elif out.accept[r] == 0:
                x.tune_fail[r] = 1
            if out.close[r]:
                x.is_open[r] = 0
        return out

    def search(self, passed, opens=True):
        """Runs the next search. Returns (racer, full)."""
        while self.ctrl.state != ASK:
            self.step()
        assert self.step(taken=1).close[self.ctrl.racer]
        assert self.ctrl.state == SEARCH
        found = self.ctrl.racer, self.ctrl.full
        self.step(verdict=passed)
        if passed:
            assert self.ctrl.state == OPENING
            (self.x.is_open if opens else self.x.health_fail)[found[0]] = 1
            self.step()
        return found

    def quiet(self):
        """Nothing happens by itself."""
        for _ in range(5):
            out = self.step()
        return self.ctrl.state == IDLE and out.busy == [0, 0]


def test_requested_racers_one_after_another():
    w = World()
    w.x.is_open = [1, 1]
    w.step(request=(0, 1), full=1)
    assert w.step().busy == [1, 1]
    assert w.search(1) == (0, 1)
    assert w.x.is_open == [1, 1]            # The other one was open all the time
    assert w.step().busy == [0, 1]
    assert w.search(1) == (1, 1) and w.quiet()


def test_failed_request_waits_for_the_driver():
    for auto_cal in (0, 1):
        w = World(auto_cal=auto_cal)
        w.step(request=(1,), full=0)
        assert w.search(0) == (1, 0)
        assert w.x.tune_fail == [0, 1] and w.quiet()


def test_failure_without_auto_cal():
    w = World()
    w.x.health_fail[0] = 1
    assert w.quiet()
    w.x.auto_cal = 1                        # Switched on later
    assert w.search(1) == (0, 0)


def test_automatic_quick_then_full():
    for flag in ("health_fail", "spread_fail"):
        w = World(auto_cal=1)
        getattr(w.x, flag)[1] = 1
        assert w.search(0) == (1, 0) and w.x.tune_fail == [0, 0]
        assert w.search(1) == (1, 1) and w.quiet()
    w.x.spread_fail[1] = 1
    w.search(0), w.search(0)
    assert w.x.tune_fail == [0, 1] and w.quiet()


def test_three_attempts_until_the_next_request():
    w = World(auto_cal=1)
    w.x.health_fail[0] = 1
    for _ in range(3):
        assert w.search(1, opens=False) == (0, 0)
    assert w.quiet()
    w.x.health_fail[1] = 1                  # Each racer has its own
    assert w.search(1) == (1, 0)
    w.step(request=(0,), full=0)
    for _ in range(4):
        assert w.search(1, opens=False)[0] == 0
    assert w.quiet()


def test_request_goes_before_a_failure():
    w = World(auto_cal=1)
    w.step(request=(1,))
    w.x.health_fail[0] = 1
    assert w.search(1)[0] == 1 and w.search(1)[0] == 0


def test_manual_racers_are_skipped():
    w = World(auto_cal=1)
    w.x.manual, w.x.health_fail = [1, 0], [1, 0]
    w.step(request=(0,))
    assert w.step().busy == [1, 0]          # For one clock, so its end is seen
    assert w.quiet()
    w.x.manual, w.x.health_fail = [0, 0], [0, 0]
    w.step(request=(1,))
    w.step(), w.step(taken=1)
    assert w.ctrl.state == SEARCH
    w.x.manual = [0, 1]
    assert w.step().abort and w.quiet()


def test_disabled_racer_waits():
    w = World()
    w.x.enable = [0, 1]
    w.step(request=(0, 1), full=1)
    assert w.search(1)[0] == 1
    assert not w.quiet() and w.ctrl.state == IDLE and w.step().busy == [1, 0]
    w.x.enable = [1, 1]
    w.step(), w.step(taken=1)
    w.x.enable = [0, 1]
    assert w.step().abort and w.step().busy == [1, 0]
    w.x.enable = [1, 1]
    assert w.search(1) == (0, 1) and w.quiet()


def test_inhibit_with_auto_cal():
    w = World(auto_cal=1)
    w.x.is_open = [1, 1]
    w.ctrl.attempts = [3, 0]
    w.x.inhibit = 1
    assert w.step().close == [1, 1]
    for _ in range(5):
        assert w.step().close == [1, 1] and w.ctrl.state == IDLE
    w.x.inhibit = 0
    assert w.search(1) == (0, 0)
    assert w.search(0) == (1, 0) and w.search(1) == (1, 1)
    assert w.quiet() and w.ctrl.attempts == [3, 0]


def test_inhibit_interrupts_a_calibration():
    for by_driver in (0, 1):
        w = World(auto_cal=1)
        if by_driver:
            w.step(request=(0,), full=1)
        else:
            w.x.health_fail[0] = 1
        w.step(), w.step(taken=1)
        w.x.inhibit = 1
        assert w.step().abort
        w.step()
        w.x.inhibit = 0
        assert w.search(1) == (0, by_driver) and w.quiet()
        assert w.ctrl.attempts == [1 - by_driver, 0]


def test_inhibit_without_auto_cal_changes_nothing():
    w = World(inhibit=1)
    w.x.is_open = [1, 1]
    assert w.step().close == [0, 0] and w.quiet()


def test_lock_starts_from_the_beginning():
    w = World()
    w.x.is_open = [0, 1]
    w.step(request=(0,), full=0)
    w.step(), w.step(taken=1)
    out = w.step(lock=1, auto_cal=1, request=(0, 1), full=1)
    assert out.abort and out.close == [1, 1]
    assert w.search(1) == (0, 1) and w.search(1) == (1, 1) and w.quiet()
