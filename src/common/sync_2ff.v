/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*!
 * @title Synchroniser
 * Two-flop synchroniser: brings one signal from outside to clk.
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module sync_2ff #(
    parameter RESET_VALUE = 1'b0
)(
    input  wire clk,
    input  wire rst_n,

    //! Input, not synchronous to clk
    input  wire d,

    //! Output, two clocks later
    output wire q
);

/* verilator lint_off SYNCASYNCNET */  // One of them makes the reset itself
reg [1:0] sync_reg;
/* verilator lint_on SYNCASYNCNET */

always @(posedge clk or negedge rst_n) begin
    if (!rst_n) sync_reg <= {2{RESET_VALUE}};
    else        sync_reg <= {sync_reg[0], d};
end

assign q = sync_reg[1];

endmodule

`resetall
