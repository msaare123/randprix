/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * A parameter has a range
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module l7_bad #(
    parameter [3:0] LIMIT = 4'd5
)(
    // Data, a level
    input  wire [3:0] d,
    output wire       q
);

assign q = d > LIMIT;

endmodule

`resetall
