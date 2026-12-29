/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * Valid stands before data
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module n3_bad (
    // One bit per beat
    input  wire s_axis_tvalid,
    input  wire s_axis_tdata,
    output wire s_axis_tready
);

assign s_axis_tready = s_axis_tdata || s_axis_tvalid;

endmodule

`resetall
