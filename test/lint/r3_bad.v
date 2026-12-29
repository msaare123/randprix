/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * One path does not set the output: a latch
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module r3_bad (
    // Data, a level
    input  wire d,
    output wire q
);

reg a;

always @* begin
    if (d) a = 1'b1;
end

assign q = a;

endmodule

`resetall
