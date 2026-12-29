/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * The case has no default
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module r3_case_bad (
    // Data, a level
    input  wire d,
    output wire q
);

reg a;

always @* begin
    a = 1'b0;
    case (d)
        1'b0: a = 1'b1;
        1'b1: a = 1'b0;
    endcase
end

assign q = a;

endmodule

`resetall
