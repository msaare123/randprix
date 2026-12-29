# Copyright Ken Pettit
# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""
LibreLane plugin: extend the tile's Metal4 power stripes over the racer
macros (see macro/power/odb_stripes.py for what the step does and why).

Based on Ken Pettit's librelane_plugin_prism_pdn.py from
https://github.com/kdp1965/ihp-um-janestreet-prism.
This file, odb_stripes.py and pdn_cfg.tcl come from the Tiny Tapeout SRAM
example, commit 15ac9bc (Apache-2.0).

LibreLane loads this file automatically, as it imports any librelane_plugin_*
module from the directory it runs in, the root of the repository. The
"meta" block in config.json runs the step right after OpenROAD.GeneratePDN.
"""
import os
from decimal import Decimal

from librelane.config import Variable
from librelane.steps import Step
from librelane.steps.odb import OdbpyStep

HERE = os.path.dirname(os.path.abspath(__file__))


@Step.factory.register()
class ExtendPowerStripes(OdbpyStep):
    id = "Project.ExtendPowerStripes"
    name = "Extend Power Stripes Over the Racers"

    config_vars = [
        Variable("EXTEND_STRIPES_LAYER", str, "The tile's vertical single-layer PDN layer.", default="Metal4"),
        Variable("EXTEND_STRIPES_CLEARANCE", Decimal, "Spacing kept between a drawn stripe and the tile's signal pins on the stripe layer.", units="µm", default=Decimal("0.24")),
        Variable("EXTEND_STRIPES_PIN_FACE_MARGIN", Decimal, "No rail via stack within this distance of a macro edge that carries pins (the stack would block the pins' escape); 0 leaves pdngen's stacks alone.", units="µm", default=Decimal("3")),
    ]

    def get_script_path(self):
        return os.path.join(HERE, "macro/power/odb_stripes.py")

    def get_command(self):
        cmd = super().get_command() + [
            "--layer", self.config["EXTEND_STRIPES_LAYER"],
            "--clearance", str(self.config["EXTEND_STRIPES_CLEARANCE"]),
            "--pin-face-margin", str(self.config["EXTEND_STRIPES_PIN_FACE_MARGIN"]),
        ]
        return cmd
