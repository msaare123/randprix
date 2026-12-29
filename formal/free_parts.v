/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * Stand-ins for the proofs. Their outputs can be anything in every clock, so
 * what is proven holds for whatever the real part gives.
 */

`resetall
`timescale 1ns / 1ps
`default_nettype none

/*
 * Replaces src/common/latch_shift.v: any key, state and random bits. That the
 * latches shift correctly is not proven, the block tests check it.
 */
module latch_shift #
(
    parameter WIDTH = 64,
    parameter GROUP = 4
)
(
    input  wire             clk,
    input  wire             rst_n,
    input  wire             copy,
    input  wire [GROUP:1]   move,
    input  wire             d,
    output wire [WIDTH-1:0] old
);

assign old = $anyseq;

endmodule

// Replaces src/common/clock_gate.v. Only latch_shift uses the gated clock
module clock_gate
(
    input  wire clk,
    input  wire en,
    output wire gclk
);

assign gclk = 1'b0;

endmodule

// Replaces the racer macro: any laps, and a ring that stops at any time or never
module racer
(
    input  wire         start,
    input  wire         clr,
    input  wire [29:0]  sel,
    output wire [13:0]  laps,
    output wire         winner,
    output wire         mon
);

assign {laps, winner, mon} = $anyseq;

endmodule

`resetall
