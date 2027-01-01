/*
 * Copyright 2027 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*!
 * @title Lap timer
 * Counts the clocks from the start of a race until lap 512. A change shows
 * that temperature or supply has changed.
 *
 *   start    a race begins. The count starts from 0
 *   mark     bit 9 of the lap counter rises: the count is the result
 *   no mark  the race was shorter, or very slow. The old result stays
 *
 * The mark comes two clocks late, and that is part of the result.
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module gp_lap_timer (
    input  wire       clk,
    input  wire       rst_n,

    //! Control, a level
    input  wire       clear,            //! 1 when another racer is selected

    //! Selected racer
    input  wire       start,            //! 1 = race, 0 = cleared
    input  wire       mark_async,       //! Bit 9 of its laps, not synchronous

    //! Result, a level. 0 = none yet
    output wire [7:0] clocks
);

reg         armed_reg;      //! Waits for the mark of this race
reg [7:0]   count_reg;
reg [7:0]   clocks_reg;

/*! ***************************************************************************
 * sync_2ff: the mark to clk
 * ************************************************************************* */
wire mark;

sync_2ff
sync_mark_inst (
    .clk    (clk),
    .rst_n  (rst_n),

    // From the racer
    .d      (mark_async),

    // Two clocks later
    .q      (mark)
);

always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
        armed_reg  <= 1'b0;
        count_reg  <= 8'd0;
        clocks_reg <= 8'd0;
    end else begin
        if (clear) begin
            armed_reg  <= 1'b0;
            count_reg  <= 8'd0;
            clocks_reg <= 8'd0;
        end else if (!start) begin
            // Not with the mark of another race
            armed_reg <= !mark;
            count_reg <= 8'd0;
        end else if (armed_reg) begin
            if (mark) clocks_reg <= count_reg;
            if (mark || (&count_reg)) begin
                armed_reg <= 1'b0;
            end else begin
                count_reg <= count_reg + 8'd1;
            end
        end
    end
end

assign clocks = clocks_reg;

endmodule

`resetall
