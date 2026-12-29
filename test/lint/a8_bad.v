/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * Lets its output float
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module a8_bad (
    // Data, a level
    input  wire d,
    output wire q
);

assign q = d ? 1'b1 : 1'bz;

endmodule

`resetall
