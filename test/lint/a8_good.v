/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * Always drives its output
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module a8_good (
    // Data, a level
    input  wire d,
    output wire q
);

assign q = d;

endmodule

`resetall
