/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * Stream signals in the right order
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module n3_good (
    // One bit per beat
    input  wire s_axis_tdata,
    input  wire s_axis_tvalid,
    output wire s_axis_tready
);

assign s_axis_tready = s_axis_tdata || s_axis_tvalid;

endmodule

`resetall
