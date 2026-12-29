/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * Every path sets the output
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module r3_good (
    // Data, a level
    input  wire d,
    output wire q
);

reg a;

always @* begin
    a = 1'b0;
    if (d) a = 1'b1;
end

assign q = a;

endmodule

`resetall
