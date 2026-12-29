/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * Every register is reset
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module a2_good (
    input  wire clk,
    input  wire rst_n,

    // Data, a level
    input  wire d,
    output wire q
);

reg q_reg;
reg old_reg;

always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
        q_reg   <= 1'b0;
        old_reg <= 1'b0;
    end else begin
        old_reg <= d;
        q_reg   <= old_reg;
    end
end

assign q = q_reg;

endmodule

`resetall
