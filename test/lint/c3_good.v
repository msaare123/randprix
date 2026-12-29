/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * Instance groups have a comment
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module c3_good (
    input  wire clk,
    input  wire rst_n,

    // Data, a level
    input  wire d,
    output wire q
);

wire a;

f1_good f1_good_inst (
    .clk    (clk),
    .rst_n  (rst_n),

    // The data bit
    .d      (d),
    .q      (a)
);

assign q = a;

endmodule

`resetall
