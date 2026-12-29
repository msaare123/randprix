/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * The case has a default
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module r3_case_good (
    // Data, a level
    input  wire d,
    output wire q
);

reg a;

always @* begin
    a = 1'b0;
    case (d)
        1'b0:    a = 1'b1;
        default: a = 1'b0;
    endcase
end

assign q = a;

endmodule

`resetall
