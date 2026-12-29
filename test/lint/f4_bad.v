/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * Has a line over 80 columns
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module f4_bad (
    input  wire clk,
    input  wire rst_n,

    // Data, a level, with a comment that goes on for much longer than the line may be
    input  wire d,
    output wire q
);

reg q_reg;

always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
        q_reg <= 1'b0;
    end else begin
        q_reg <= d;
    end
end

assign q = q_reg;

endmodule

`resetall
