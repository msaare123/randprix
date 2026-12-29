# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Full SPICE set, for changes to the ring and before the final build.

Usage: python -m spice.full [layout] corners | mismatch | tuning | noise | ending [racers] ...

With `layout`, every run uses the wires of macro/racer/layout, and the load that
the winner output has in the chip. Without it, every wire is a guess of 1.5 fF.

Prints a table, saves every number in spice/.out/ and exits with 1 outside
the limits. A simulation that fails stops the run.
"""
import dataclasses
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from model.calibrate import calibrate
from model.mock_ring import Racer
from model.tuner import PASS, Tuner
from spice.limits import within
from spice.noise import flicker_currents, gap_steps, noise_density
from spice.ring import Ring, drift, simulate
from spice.wires import LAYOUT

OUT = Path(__file__).parent / ".out"
# Settings of every ring in the runs, changed by the word `layout`
BASE = {}
# In the chip a wire and two inputs hang on winner, 9 to 48 fF in the builds so
# far, and nothing hangs on its dummy. More than 50 fF changes little
IN_LAYOUT = {"layout": LAYOUT, "winner_ff": 50.0, "dummy_ff": 0.0}
CONDITIONS = {"tt": {}, "ss": {"corner": "ss"}, "ff": {"corner": "ff"}, "sf": {"corner": "sf"},
              "fs": {"corner": "fs"}, "fast": {"temp": -40, "vdd": 1.32},
              "slow": {"temp": 125, "vdd": 1.08},
              "fastest": {"corner": "ff", "temp": -40, "vdd": 1.32},
              "slowest": {"corner": "ss", "temp": 125, "vdd": 1.08}}


def parallel(function, items):
    with ThreadPoolExecutor(max(1, (os.cpu_count() or 2) - 2)) as pool:
        return list(pool.map(function, items))


def ring(**settings):
    return Ring(**{**BASE, **settings})


def corners(_):
    """Neutrality, trim steps and lap time at every corner."""
    trims = [{}, {"coarse": 1}, {"medium": 1}]
    runs = parallel(lambda j: drift(ring(**CONDITIONS[j[0]], **trims[j[1]])),
                    [(c, t) for c in CONDITIONS for t in range(3)])
    data, ok = {}, True
    print(f"{'':8} {'lap ps':>7} {'matched':>8} {'coarse':>7} {'medium':>7}")
    for i, name in enumerate(CONDITIONS):
        (zero, lap), (coarse, _), (medium, _) = runs[3 * i:3 * i + 3]
        row = {"lap_ps": lap, "matched": zero, "coarse": coarse - zero, "medium": medium - zero}
        # Wires are never perfectly equal, so a layout has its own limit
        limits = {k: ("layout" if BASE and k == "matched" else "corners") for k in row}
        good = all(within(limits[k], k, v) for k, v in row.items())
        print(f"{name:8} {lap:7.0f} {zero:8.2f} {row['coarse']:7.1f} {row['medium']:7.1f}"
              f"{'' if good else '   OUTSIDE LIMITS'}")
        data[name], ok = row, ok and good
    return data, ok


def mismatch(racers):
    """Untrimmed offsets of many racers, and how far a new choice pattern moves them."""
    n = racers or 100
    jobs = [(seed, c) for seed in range(1, n + 1) for c in ((0x5555, 0x9D3A) if seed <= n // 4 else (0x5555,))]
    runs = dict(zip(jobs, parallel(lambda j: drift(ring(seed=j[0], choice=j[1]))[0], jobs)))
    offsets = np.array([runs[s, 0x5555] for s in range(1, n + 1)])
    moves = np.array([runs[s, 0x9D3A] - runs[s, 0x5555] for s in range(1, n // 4 + 1)])
    row = {"sigma": float(offsets.std(ddof=1)), "worst": float(abs(offsets).max()),
           "choice_sigma": float(np.sqrt((moves ** 2).mean()))}
    print(f"{n} racers: sigma {row['sigma']:.1f} ps, worst {row['worst']:.1f} ps, mean "
          f"{offsets.mean():.1f} ps; new choice pattern {row['choice_sigma']:.1f} ps (1 sigma)")
    ok = all(within("mismatch", k, v) for k, v in row.items())
    return {**row, "offsets": offsets.tolist(), "moves": moves.tolist()}, ok


class SpiceRacer(Racer):
    """A mock ring whose mismatch at each trim setting comes from SPICE."""
    seed = 0

    def mismatch(self, coarse=0, medium=0, choice=0):
        return drift(ring(coarse=coarse, medium=medium, choice=choice, seed=self.seed))[0]


def tuning(racers):
    """The real tuner decides, SPICE gives the drift, the mock ring draws the races."""
    def one(seed):
        racer = SpiceRacer()
        racer.seed = seed
        verdict, trim, count = calibrate(racer, np.random.default_rng(seed), Tuner())
        return {"seed": seed, "passed": verdict == PASS, "trim": trim, "measurements": count,
                "drift": racer.mismatch(*trim)}
    # Not the racers of the mismatch run
    data = parallel(one, range(1001, 1001 + (racers or 20)))
    for r in data:
        print(f"racer {r['seed']}: {'passed' if r['passed'] else 'FAILED'} after {r['measurements']:2} "
              f"measurements, trim {r['trim'][0]:+d} {r['trim'][1]:+d} {r['trim'][2]:04x}, "
              f"drift {r['drift']:+.2f} ps")
    share = sum(r["passed"] for r in data) / len(data)
    print(f"{share:.0%} of {len(data)} racers tuned")
    return data, within("tuning", "passed", share)


def noise(runs):
    """Thermal noise per lap, and flicker noise from race to race."""
    runs = runs or 12
    data, ok = {}, True
    for name in ("tt", "fast", "slow"):
        # Eight laps give seven independent steps, after one lap to settle
        long = ring(**CONDITIONS[name], laps=9.3, step_ps=2.5)
        quiet = noise_density(long)
        steps = np.array(parallel(lambda s: gap_steps(long, quiet, s)[-7:], range(1, runs + 1)))
        steps -= steps.mean()
        per_lap = float(steps.std())
        # The noise that adds up over seven laps, per square root of a lap
        adding_up = float(np.sqrt((steps.sum(axis=1) ** 2).mean() / steps.shape[1]))
        short = ring(**CONDITIONS[name])
        quiet = noise_density(short, "sfl")
        still = drift(short)[0]
        flicker = np.array(parallel(
            lambda s: gap_steps(short, quiet, s, flicker_currents)[-1] - still, range(1, 2 * runs + 1)))
        row = {"thermal": per_lap, "flicker": float(np.sqrt((flicker ** 2).mean()))}
        good = all(within("noise", k, v) for k, v in row.items())
        print(f"{name:6} thermal {per_lap:.2f} ps per lap (adding up {adding_up:.2f}), from {steps.size} laps; "
              f"flicker {row['flicker']:.3f} ps from race to race{'' if good else '   OUTSIDE LIMITS'}", flush=True)
        data[name] = {**row, "adding_up": adding_up, "steps": steps.tolist(), "flicker_runs": flicker.tolist()}
        ok = ok and good
    return data, ok


def final_count(racer):
    """Lap counter after a complete race."""
    bits = 4
    racer = dataclasses.replace(racer, counter_bits=bits, save=tuple(f"q{i}" for i in range(bits)))
    wave, half = simulate(racer), racer.vdd / 2
    late = wave[:, 0] > wave[-1, 0] - 1.5 * racer.lap_guess_ns * 1000
    if np.ptp(wave[late, 1]) > 0.1 * racer.vdd:
        raise RuntimeError("the race was still running")
    return sum(int(wave[-1, 2 + i] > half) << i for i in range(bits))


def changes(racer, gaps):
    """[(gap, count above it)]: the gaps at which the final count of a race changes."""
    side = 1 if racer.medium > 0 else -1

    def count(new):
        jobs = [dataclasses.replace(racer, skew_ps=side * (racer.skew_ps - g)) for g in new]
        return dict(zip(new, parallel(final_count, jobs)))
    known = count(gaps)
    for _ in range(3):      # Each round makes the steps four times finer
        points = sorted(known)
        steps = [(a, b) for a, b in zip(points, points[1:]) if known[a] != known[b]]
        known |= count([a + (b - a) * k / 4 for a, b in steps for k in (1, 2, 3)])
    points = sorted(known)
    found = [(a, b) for a, b in zip(points, points[1:]) if known[a] != known[b]]
    if any(known[b] - known[a] != 1 for a, b in found):
        raise RuntimeError(f"the count does not rise by one: {known}")
    return [((a + b) / 2, known[b]) for a, b in found]


def ending(_, only=None):
    """How much more often the last lap is lost for one value of laps[0].

    Races start just before the end, with a gap that grows in fine steps. The
    count then grows by one again and again. If every last lap were counted
    alike, even and odd counts would have equally wide ranges of the gap.
    """
    data, ok = {}, True
    for name in ("tt", "fast", "slow"):
        lap = drift(ring(**CONDITIONS[name]))[1]
        # The load on winner slows winner 1 down, so two steps bring it to equal speed
        for winner, medium in ((0, -1), (1, 2 if BASE else 1)):
            if only and only != (name, winner):
                continue
            racer = ring(**CONDITIONS[name], medium=medium, laps=12, skew_ps=lap / 2)
            # A ring that drifts fast needs a wider range of gaps for four changes
            for points in (9, 14):
                found = changes(racer, [lap * (0.070 + 0.0020 * i) for i in range(points)])
                if len(found) >= 4:
                    break
            else:
                raise RuntimeError(f"only {len(found)} changes of the count")
            width = [b[0] - a[0] for a, b in zip(found, found[1:])]
            # The range of one count against its two neighbours
            lost = [(w / np.sqrt(a * b) - 1) / 2 * (1 if n % 2 else -1)
                    for a, w, b, (_, n) in zip(width, width[1:], width[2:], found[1:])]
            miss = float(np.mean(lost))
            good = within("ending", "miss", miss)
            print(f"{name:6} winner {winner}: odd counts {miss:+.3f} laps wider, from {len(found)} changes"
                  f"{'' if good else '   OUTSIDE LIMITS'}", flush=True)
            data[f"{name} {winner}"] = {"miss": miss, "changes": found}
            ok = ok and good
    return data, ok


def main(args):
    OUT.mkdir(exist_ok=True)
    prefix = ""
    if "layout" in args:
        args = [a for a in args if a != "layout"]
        BASE.update(IN_LAYOUT)
        prefix = "layout_"
    all_ok, sets = True, {"corners": corners, "mismatch": mismatch, "tuning": tuning,
                    "noise": noise, "ending": ending}
    names = [a for a in args if a in sets]
    number = next((int(a) for a in args if a.isdigit()), None)
    if not names or len(names) + (number is not None) != len(args):
        sys.exit(__doc__)
    for name in names:
        start = time.time()
        data, ok = sets[name](number)
        (OUT / f"{prefix}{name}.json").write_text(json.dumps(data, indent=1))
        print(f"{name}: {'ok' if ok else 'OUTSIDE LIMITS'}, {time.time() - start:.0f} s\n", flush=True)
        all_ok &= ok
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
