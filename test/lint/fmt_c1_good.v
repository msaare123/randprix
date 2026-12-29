/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * Comments start with a capital letter
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module fmt_c1_good (
    // Data, a level
    input  wire d,
    output wire q
);

// A plain wire
assign q = d;

endmodule

`resetall
