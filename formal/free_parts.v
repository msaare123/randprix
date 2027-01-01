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
