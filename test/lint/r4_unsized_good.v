/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * Constants have a width
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module r4_unsized_good (
    input  wire clk,
    input  wire rst_n,

    // Data, a level
    input  wire d,
    output wire q
);

reg [3:0] cnt_reg;

always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
        cnt_reg <= 4'd0;
    end else if (d) begin
        cnt_reg <= cnt_reg + 4'd1;
    end
end

assign q = ^cnt_reg;

endmodule

`resetall
