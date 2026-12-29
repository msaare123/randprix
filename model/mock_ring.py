# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Mock ring: stands in for the real ring oscillator, which is analog.

SPICE is too slow for whole races with noise, and a Verilog simulator cannot
run the ring at all. This mock gives lap counts with realistic statistics.

Used for
  - trying the tuner and the limits on thousands of simulated chips
  - checking racer_model.v, the Verilog mock used in RTL simulation

Not a model of a block to build in RTL, and no proof of randomness: the noise
per lap is an input, taken from SPICE. Only SPICE and the chip can confirm it.

How it works

The gap between the two edges starts at half a lap. Every lap adds the
mismatch and some noise. The race ends when the gap comes within close_ps of
either end, or at the timeout.

  walk    follows the gap lap by lap, as the architecture describes it
  race    draws the lap count directly from its distribution, much faster

Sign convention: a positive mismatch widens the gap. A race that ends with the
gap wide open has winner 1, one that ends with the gap closed has winner 0.
"""
import math
from dataclasses import dataclass, field

import numpy as np

from model.params import PARAMS

RING, TRIM = PARAMS["ring"], PARAMS["trim"]

# A walk checked once per lap overshoots its limit by this many noise sigmas
# on average. It is -zeta(1/2) / sqrt(2 pi), a standard result.
OVERSHOOT = 0.5826

# Below this mismatch every race times out, so its exact value has no effect
MIN_MISMATCH_PS = 1e-3


@dataclass
class Races:
    """Results of many races, one array element per race."""
    laps: np.ndarray        # Lap counter; at a timeout, the laps run so far
    winner: np.ndarray      # Always 0 at a timeout, where it has no meaning
    timeout: np.ndarray

    @property
    def bit(self):
        """The random bit, laps[1]."""
        return (self.laps >> 1) & 1


@dataclass
class Racer:
    """One mock ring with its own manufacturing differences. All values in ps per lap."""
    offset_ps: float = 0.0
    choice_ps: np.ndarray = field(default_factory=lambda: np.zeros(TRIM["choice_bits"]))
    lap_ps: float = RING["lap_ps"]["typical"]
    noise_ps: float = RING["noise_ps"]
    flicker_ps: float = RING["flicker_ps"]      # Random mismatch change, new for each race
    coarse_ps: float = RING["coarse_ps"]
    medium_ps: float = RING["medium_ps"]
    close_ps: float = RING["close_ps"]
    miss_laps: float = RING["miss_laps"]
    miss_bit: int = 0       # Value of laps[0] before the lap that is lost
    timeout_clocks: int = PARAMS["race"]["timeout_clocks"]

    @classmethod
    def sample(cls, rng, corner="typical", **kw):
        """A racer with random mismatch, as it could come from the factory.

        Delay differences are assumed to scale with the lap time. For the coarse
        step this gives 19 to 45 ps, and SPICE gave 20 to 45. The noise does not scale.
        """
        lap = RING["lap_ps"][corner]
        scale = lap / RING["lap_ps"]["typical"]
        return cls(offset_ps=rng.normal(0, scale * RING["offset_sigma_ps"]),
                   choice_ps=rng.normal(0, scale * RING["choice_sigma_ps"], TRIM["choice_bits"]),
                   **{"lap_ps": lap, "coarse_ps": scale * RING["coarse_ps"],
                      "medium_ps": scale * RING["medium_ps"], **kw})

    @property
    def max_laps(self):
        """Laps that fit before the timeout."""
        return int(self.timeout_clocks * PARAMS["clock_ns"] * 1000 / self.lap_ps)

    @property
    def distance_ps(self):
        """How far the gap moves before the race ends."""
        return self.lap_ps / 2 - self.close_ps

    def mismatch(self, coarse=0, medium=0, choice=0):
        """Change of the gap per lap at a trim setting. choice is a 16-bit number."""
        if abs(coarse) > TRIM["coarse_max"] or abs(medium) > TRIM["medium_max"]:
            raise ValueError(f"trim out of range: coarse {coarse}, medium {medium}")
        bits = (choice >> np.arange(TRIM["choice_bits"])) & 1
        return (self.offset_ps + coarse * self.coarse_ps + medium * self.medium_ps
                + float(bits @ self.choice_ps))

    def expected(self, mismatch):
        """Average laps and spread from the formula in the architecture."""
        m = abs(mismatch)
        mean = self.distance_ps / m
        return mean, self.noise_ps * math.sqrt(mean) / m

    def walk(self, mismatch, n, rng):
        """n races, lap by lap."""
        mismatch = mismatch + rng.normal(0, self.flicker_ps, n)
        gap = np.full(n, self.lap_ps / 2)
        laps = np.full(n, self.max_laps + 1)
        winner = np.zeros(n, dtype=int)
        running = np.arange(n)
        for lap in range(1, self.max_laps + 1):
            gap = gap + mismatch + rng.normal(0, self.noise_ps, len(gap))
            wide = gap >= self.lap_ps - self.close_ps
            done = wide | (gap <= self.close_ps)
            if done.any():
                laps[running[done]] = lap
                winner[running[done]] = wide[done]
                running, gap, mismatch = running[~done], gap[~done], mismatch[~done]
                if not len(running):
                    break
        return self._count(laps, winner, rng)

    def race(self, mismatch, n, rng):
        """n races, drawn directly.

        The time a drifting random walk needs to reach a limit has an inverse
        Gaussian distribution. The other limit is ignored: before the timeout
        the noise moves the gap by tens of ps, and the limit is over 1000 ps away.
        """
        mismatch = mismatch + rng.normal(0, self.flicker_ps, n)
        m = np.maximum(abs(mismatch), MIN_MISMATCH_PS)
        distance = self.distance_ps + OVERSHOOT * self.noise_ps
        t = rng.wald(distance / m, (distance / self.noise_ps) ** 2, n)
        laps = np.minimum(np.ceil(t), self.max_laps + 1).astype(int)
        return self._count(laps, (mismatch > 0).astype(int), rng)

    def _count(self, laps, winner, rng):
        """What the lap counter shows: timeout, and the last lap that gets lost."""
        timeout = laps > self.max_laps
        before = (laps - 1) & 1
        lost = ~timeout & (before == self.miss_bit) & (rng.random(len(laps)) < self.miss_laps)
        return Races(laps=np.where(timeout, self.max_laps, laps - lost),
                     winner=np.where(timeout, 0, winner), timeout=timeout)


def bit_bias(sigma, bit=1, miss_laps=RING["miss_laps"], miss_bit=0):
    """Largest distance of P(laps[bit] = 1) from one half, for a lap count that is
    normally distributed with this sigma, over all positions of the average."""
    worst = 0.0
    width = math.ceil(12 * sigma) + 4
    for step in range(64):
        mean = 4 * width + step / 16
        def cdf(x):
            return 0.5 * math.erfc((mean - x) / (sigma * math.sqrt(2)))
        # Sum +p for a 1 and -p for a 0, so tiny differences survive rounding
        terms = []
        for n in range(3 * width, 5 * width + 4):
            p = cdf(n + 1) - cdf(n)
            miss = miss_laps if (n - 1) & 1 == miss_bit else 0.0
            for count, part in ((n, p * (1 - miss)), (n - 1, p * miss)):
                terms.append(part if (count >> bit) & 1 else -part)
        worst = max(worst, abs(math.fsum(terms)) / 2)
    return worst
