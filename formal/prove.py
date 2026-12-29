# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Proves the checkers in this folder with the solver of yosys, by induction.

Usage: python3 formal/prove.py [proof ...]    (no argument: all of PROOFS)

The names in a checker decide what happens to a signal. The first three are
always one bit:

  p_...    a property, proven for every clock after the reset
  h_...    a helper, proven as well. It tells the solver what can be reached
  a_...    an assumption about the inputs
  //= x    the wire on this line is the signal x inside the design. [*] stands
           for all racers, the last one highest

For each proof: read_checker finds these names, yosys_script writes the commands,
run_yosys runs them, and explain turns a failure into a readable message.
"""
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
SRC = HERE.parent / "src"
MAX_STEPS = 4       # Longest induction that is tried

PADDOCK = ["paddock/pd_core.v", "paddock/pd_ctrl.v", "paddock/pd_ascon.v", "paddock/pd_ascon_perm.v"]
GENERATOR = ["common/sync_2ff.v", *(f"randprix/{path.name}" for path in sorted((SRC / "randprix").glob("*.v")))]


class Proof(NamedTuple):
    top: str                    # Module of the checker, in the file of the same name
    rtl: list                   # Files in src/
    racers: int | None = None   # N_RACERS, if the checker has it


PROOFS = {
    "pd_core": Proof("pd_core_fv", PADDOCK),
    "gp_race_ctrl": Proof("gp_race_ctrl_fv", ["randprix/gp_race_ctrl.v"]),
    "gp_health_gate": Proof("gp_health_gate_fv", ["randprix/gp_health_gate.v"]),
    "gp_trng_core:1": Proof("gp_trng_core_fv", GENERATOR, racers=1),
    "gp_trng_core:2": Proof("gp_trng_core_fv", GENERATOR, racers=2),
}


class ProofError(Exception):
    """The proof did not run, so it says nothing about the design."""


class Checker(NamedTuple):
    """The names that were found in a checker."""
    goals: list         # p_ and h_: what is proven
    assumptions: list   # a_
    inside: list        # (wire, signal inside the design), from the lines with //=


def read_checker(path):
    text = path.read_text()

    # wire [1:0]  state;      //= dut.state_reg
    inside = re.findall(r"^wire\s+(?:\[[^\]]*\]\s*)?(\w+);\s*//= (\S+)$", text, re.M)
    if len(inside) != text.count("//="):
        raise ProofError(f"{path.name}: a line with //= is not understood")

    # wire p_no_clear_in_race = ...
    properties, helpers, assumptions = (re.findall(rf"^wire\s+({kind}_\w+)", text, re.M) for kind in "pha")

    # A name that is used, but not found above, would silently not be proven
    code = re.sub(r"//.*", "", text)
    missed = set(re.findall(r"\b[pha]_\w+", code)) - {*properties, *helpers, *assumptions}
    if missed:
        raise ProofError(f"{path.name}: not a wire of one bit: {missed}")

    return Checker(properties + helpers, assumptions, inside)


def connect_inside(wire, signal, racers):
    """Commands that connect a wire of the checker to a signal inside the design."""
    if "*" in signal:
        signals = [signal.replace("*", str(i)) for i in reversed(range(racers))]
    else:
        signals = [signal]

    # Each must exist, or its misspelt name would leave a free signal. The ?
    # matches any character, because [ ] have a meaning of their own in select
    commands = [f"select -assert-count 1 w:{re.sub(r'[][]', '?', s)}" for s in signals]
    joined = ",".join("\\" + s for s in signals)
    return [*commands, f"connect -nomap -nounset -set {wire} {joined}"]


def yosys_script(proof, checker):
    top = proof.top
    shown = [*checker.goals, *checker.assumptions, *(wire for wire, _ in checker.inside)]
    files = [HERE / "free_parts.v", *(SRC / file for file in proof.rtl), HERE / f"{top}.v"]

    commands = [f"read_verilog -formal -sv {file}" for file in files]
    if proof.racers:
        commands.append(f"chparam -set N_RACERS {proof.racers} {top}")
    commands += [f"hierarchy -check -top {top}", "proc", "flatten"]

    commands.append(f"cd {top}")
    for wire, signal in checker.inside:
        commands += connect_inside(wire, signal, proof.racers)
    commands.append("setattr -set keep 1 " + " ".join(f"w:{name}" for name in shown))
    commands.append("cd ..")

    commands += ["memory_map", "async2sync", "dffunmap", "opt"]
    commands.append("check -assert")    # A signal without a driver would be free as well

    commands.append(" ".join([
        f"sat -tempinduct -seq 1 -maxsteps {MAX_STEPS}",    # -seq 1: the first step is the reset
        *(f"-prove {name} 1'1" for name in checker.goals),
        *(f"-set {name} 1'1" for name in checker.assumptions),
        *(f"-show {name}" for name in shown),
        "-show-inputs", top]))
    return "\n".join(commands) + "\n"


def run_yosys(script):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "prove.ys"
        path.write_text(script)
        done = subprocess.run(["yosys", "-s", str(path)], capture_output=True, text=True, timeout=300)
    if done.returncode:
        raise ProofError(f"yosys ended with {done.returncode}\n{done.stderr.strip() or done.stdout[-2000:]}")
    return done.stdout


def explain(log, goals):
    """What failed, why, and the value of every signal at each clock."""
    if "SAT temporal induction proof finished - model found for base case: FAIL!" in log:
        reason = "goes wrong this soon after a reset"
    elif "Reached maximum number of time steps -> proof failed." in log:
        reason = "is not proven, from a state that may or may not be reachable"
    else:
        raise ProofError(f"no result from yosys\n{log[-2000:]}")

    # The last table of the log has a line for each clock and signal:
    #   Time  Signal Name  Dec  Hex  Bin
    trace = {}
    last_table = log[log.rfind("Signal Name"):]
    for signal, bits in re.findall(r"^\s+\d+ \\(\S+)\s+\S+\s+\S+\s+([01x]+)\s*$", last_table, re.M):
        trace.setdefault(signal, []).append(bits)

    failed = [goal for goal in goals if goal in trace and trace[goal][-1] == "0"]
    lines = [f"{', '.join(failed)} {reason}. Clock by clock, in hex:"]
    for signal, values in trace.items():
        if signal not in goals:
            digits = ("x" if "x" in bits else f"{int(bits, 2):x}" for bits in values)
            lines.append(f"  {signal:24}" + " ".join(f"{d:>4}" for d in digits))
    return "\n".join(lines)


def prove(name):
    """None if everything is proven, otherwise a text that tells why not."""
    proof = PROOFS[name]
    checker = read_checker(HERE / f"{proof.top}.v")
    log = run_yosys(yosys_script(proof, checker))
    if "Induction step proven: SUCCESS!" in log:
        return None
    return f"{name}: {explain(log, checker.goals)}"


def main():
    failures = 0
    for name in sys.argv[1:] or PROOFS:
        failure = prove(name)
        print(failure or f"{name}: proven")
        failures += failure is not None
    sys.exit(failures > 0)


if __name__ == "__main__":
    main()
