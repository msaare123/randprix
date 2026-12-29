/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * Declarations are aligned
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module fmt_l2_good (
    // Data, a level
    input  wire d,
    output wire q
);

wire        a     = d;
wire [1:0]  b_sig = {d, a};

assign q = ^b_sig;

endmodule

`resetall
