/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * Leaves the cell choice to synthesis
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module a7_good (
    // Data, a level
    input  wire d,
    output wire q
);

assign q = !d;

endmodule

`resetall
