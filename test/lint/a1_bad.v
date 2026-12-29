/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * Register with an initial value
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module a1_bad (
    input  wire clk,
    input  wire rst_n,

    // Data, a level
    input  wire d,
    output wire q
);

/* verilator lint_off PROCASSINIT */  // Not the point here
reg q_reg = 1'b0;
/* verilator lint_on PROCASSINIT */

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
