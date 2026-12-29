# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""
LibreLane plugin: the symmetric layout of the racer macro. The steps replace
automatic placement and routing in macro/racer/config.json. What they do and
why is in macro/racer/layout_place.py and layout_route.py.

LibreLane loads this file automatically, as it imports any librelane_plugin_*
module from the directory it runs in, the root of the repository.
"""
import os

from librelane.steps import Step
from librelane.steps.odb import OdbpyStep

HERE = os.path.dirname(os.path.abspath(__file__))


@Step.factory.register()
class PlaceRacer(OdbpyStep):
    id = "Racer.Place"
    name = "Place the Racer Symmetrically"

    def get_script_path(self):
        return os.path.join(HERE, "macro/racer/layout_place.py")


@Step.factory.register()
class RouteRacer(OdbpyStep):
    id = "Racer.Route"
    name = "Route the Racer Symmetrically"

    def get_script_path(self):
        return os.path.join(HERE, "macro/racer/layout_route.py")

    def get_command(self):
        return super().get_command() + ["--folder", self.step_dir]
