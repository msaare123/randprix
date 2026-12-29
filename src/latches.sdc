# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0

# Timing rules: those of LibreLane, and three for the latches of latch_shift
source $::env(FALLBACK_SDC)

# The input of a latch settles at least one clock before it opens and stands
# still until it closes. test/common/latch_model.v checks both in the block
# tests. So no path goes straight through an open latch. Without this, all
# latches count as open together and their delays add up in a ring.
set_disable_timing -from D -to Q [get_lib_cells */sg13cmos5l_dlhrq_1]
set latch_inputs [get_pins -of_objects [get_cells -hierarchical *latch_inst] -filter "name==D"]
set_multicycle_path 2 -setup -to $latch_inputs
set_multicycle_path 1 -hold -to $latch_inputs
