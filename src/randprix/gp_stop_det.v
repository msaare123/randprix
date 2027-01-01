/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*!
 * @title Stop detector
 * Finds out when the ring has stopped, from the lowest bits of its lap count.
 *
 *   sample    they pass through two registers, together with start
 *   compare   neighbours are equal, and both are from within the race
 *   stopped   four equal samples in a row
 *
 * The count is not synchronous to clk, and its bits change one after another.
 * A sample can therefore show a count that never was. Fewer bits or samples can
 * repeat while the ring runs, see model/stop_det.py.
 *
 * Once stopped is 1, the count has been still for at least three clocks. The
 * whole count and the winner can then be read straight from the racer.
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module gp_stop_det (
    input  wire       clk,
    input  wire       rst_n,

    //! Control, a level: 1 during a race
    input  wire       start,

    //! Lowest bits of the lap count, not synchronous to clk
    input  wire [4:0] laps_async,

    //! Level. Goes back to 0 two clocks after start
    output wire       stopped
);

reg [5:0]   a_reg;          //! Newest sample: start, laps
reg [5:0]   b_reg;          //! The one before
reg [1:0]   equal_reg;      //! Equal neighbours in a row, stops at 3

always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
        a_reg     <= 6'd0;
        b_reg     <= 6'd0;
        equal_reg <= 2'd0;
    end else begin
        a_reg <= {start, laps_async};
        b_reg <= a_reg;
        if (!b_reg[5] || a_reg != b_reg) begin
            equal_reg <= 2'd0;
        end else if (!stopped) begin
            equal_reg <= equal_reg + 2'd1;
        end
    end
end

assign stopped = equal_reg == 2'd3;

endmodule

`resetall
