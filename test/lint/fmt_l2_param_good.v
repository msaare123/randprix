/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * Parameters are aligned
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module fmt_l2_param_good #(
    parameter LIMIT = 4'd5,     // Smallest d
    parameter INV   = 1'b0      // 1 turns the result round
)(
    // Data, a level
    input  wire [3:0] d,
    output wire       q
);

assign q = (d > LIMIT) ^ INV;

endmodule

`resetall
