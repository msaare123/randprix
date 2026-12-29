/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * Register does not end in _reg
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module n1_bad (
    input  wire clk,
    input  wire rst_n,

    // Data, a level
    input  wire d,
    output wire q
);

reg state;

always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
        state <= 1'b0;
    end else begin
        state <= d;
    end
end

assign q = state;

endmodule

`resetall
