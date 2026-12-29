/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * Uses the SystemVerilog type logic
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module f3_bad (
    // Data, a level
    input  wire d,
    output wire q
);

logic a;

assign a    = d;
assign q    = a;

endmodule

`resetall
