/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*!
 * @title Latch
 * Latch with reset: q follows d while gate is 1, and holds it while gate is 0.
 *
 * d must stand still while gate is 1. The timing check of the layout relies on
 * it, and test/common/latch_model.v checks it.
 *
 * Synthesis names the library cell. Left to itself, it builds the reset from
 * extra gates around every latch.
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module latch (
    input  wire rst_n,

    //! A gated clock, from [clock_gate]
    input  wire gate,

    //! Data
    input  wire d,
    output wire q
);

`ifdef SYNTHESIS

sg13cmos5l_dlhrq_1 latch_inst (
    // Reset
    .RESET_B    (rst_n),

    // Gated clock
    .GATE       (gate),

    // Data
    .D          (d),
    .Q          (q)
);

`else

/* verilator lint_off UNOPTFLAT */  // Latches in a ring never open together
reg held;
/* verilator lint_on UNOPTFLAT */

/* verilator lint_off LATCH */  // The latch is wanted here
always @* begin
    if (!rst_n)    held = 1'b0;
    else if (gate) held = d;
end
/* verilator lint_on LATCH */

assign q = held;

`endif

endmodule

`resetall
