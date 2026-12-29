/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * Parameters take width and sign from their default
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module l7_good #(
    parameter LIMIT = 4'd5
)(
    // Data, a level
    input  wire [3:0] d,
    output wire       q
);

assign q = d > LIMIT;

endmodule

`resetall
