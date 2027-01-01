/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*!
 * @title Race statistics
 * Measures the spread and the average of 256 races of one racer.
 *
 *   acc      sum of squared differences between consecutive races
 *   sum      sum of the lap counts
 *   winner   the edge that has won most races, 0 after a tie
 *   tmo      races that timed out. They add nothing to the other three
 *
 * acc, sum and tmo stop once they are past every limit, at 16,384, 786,432 and
 * 31. A higher acc or sum means the same.
 *
 *   request  says which racer. The sender of races selects by m_racer
 *   races    are taken one by one, and ignored while nothing is measured
 *   result   waits until it is taken
 *
 * A difference d is squared by adding 1 + 3 + 5 + ... + (2d - 1), one term per
 * clock. This needs no multiplier, and is done long before the next race of a
 * healthy racer. If not, that race waits.
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module gp_stats #(
    parameter DIFF_MAX = 8'd255,    //! Limit of one difference
    parameter STOP_TMO = 5'd9       //! Timeouts that end it early
)(
    input  wire        clk,
    input  wire        rst_n,

    //! Control, a level: 1 drops the measurement
    input  wire        cancel,

    //! Measurement request input
    input  wire [ 1:0] s_racer,
    input  wire [ 2:0] s_skip,          //! Races to ignore first
    input  wire        s_stop_early,    //! 1 = end at 9 timeouts
    input  wire        s_valid,
    output wire        s_ready,

    //! Race result input, one beat per race of the racer in m_racer
    input  wire [13:0] s_race_laps,
    input  wire        s_race_winner,
    input  wire        s_race_timeout,
    input  wire        s_race_valid,
    output wire        s_race_ready,

    //! Racer of the present measurement, a level
    output wire [ 1:0] m_racer,

    //! Result output, for the racer in m_racer. Withdrawn by cancel
    output wire [14:0] m_acc,
    output wire [19:0] m_sum,
    output wire        m_winner,
    output wire [ 4:0] m_tmo,
    output wire        m_valid,
    input  wire        m_ready
);

reg                 busy_reg;
reg        [ 1:0]   racer_reg;
reg                 stop_early_reg;
reg        [ 2:0]   skip_reg;           //! Races still to ignore
reg        [ 8:0]   races_reg;          //! Races counted, up to 256
reg        [13:0]   last_reg;           //! Laps of the race before
reg                 last_valid_reg;     //! 0 if there is no race before
reg        [ 7:0]   diff_reg;           //! Terms of the square still to add
reg        [14:0]   acc_reg;
reg        [19:0]   sum_reg;
reg signed [ 8:0]   lead_reg;           //! Wins of edge 1 minus wins of edge 0
reg        [ 4:0]   tmo_reg;

wire squaring = |diff_reg;
wire all_in   = races_reg[8] || (stop_early_reg && tmo_reg == STOP_TMO);

// Past every limit, with room for the last step
wire acc_top = acc_reg[14];
wire sum_top = &sum_reg[19:18];
wire tmo_top = &tmo_reg;

// 256 wins of edge 1 do not fit, and 255 decide the same
wire signed [8:0] lead_step = !s_race_winner ? -9'sd1 :
                              lead_reg == 9'sd255 ? 9'sd0 : 9'sd1;

wire start = s_valid && s_ready;
wire race  = s_race_valid && s_race_ready && busy_reg && !all_in;

// Distance to the race before, limited to 8 bits
wire [13:0] diff    = s_race_laps > last_reg ? s_race_laps - last_reg
                                             : last_reg - s_race_laps;
wire [7:0] diff_8  = diff > {6'd0, DIFF_MAX} ? DIFF_MAX : diff[7:0];
wire [7:0] diff_m1 = diff_reg - 8'd1;

always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
        busy_reg       <= 1'b0;
        racer_reg      <= 2'd0;
        stop_early_reg <= 1'b0;
        skip_reg       <= 3'd0;
        races_reg      <= 9'd0;
        last_reg       <= 14'd0;
        last_valid_reg <= 1'b0;
        diff_reg       <= 8'd0;
        acc_reg        <= 15'd0;
        sum_reg        <= 20'd0;
        lead_reg       <= 9'sd0;
        tmo_reg        <= 5'd0;
    end else begin
        if (squaring) begin
            if (!acc_top) acc_reg <= acc_reg + {6'd0, diff_m1, 1'b1};
            diff_reg <= diff_m1;
        end

        if (race && (|skip_reg)) begin
            skip_reg <= skip_reg - 3'd1;
        end else if (race) begin
            races_reg      <= races_reg + 9'd1;
            last_valid_reg <= !s_race_timeout;
            if (s_race_timeout) begin
                if (!tmo_top) tmo_reg <= tmo_reg + 5'd1;
            end else begin
                if (!sum_top) sum_reg <= sum_reg + {6'd0, s_race_laps};
                lead_reg <= lead_reg + lead_step;
                last_reg <= s_race_laps;
                if (last_valid_reg) diff_reg <= diff_8;
            end
        end

        if (start) begin
            busy_reg       <= 1'b1;
            racer_reg      <= s_racer;
            stop_early_reg <= s_stop_early;
        end else if (cancel || (m_valid && m_ready)) begin
            busy_reg <= 1'b0;
        end

        if (start) begin
            skip_reg       <= s_skip;
            races_reg      <= 9'd0;
            last_valid_reg <= 1'b0;
            diff_reg       <= 8'd0;
            acc_reg        <= 15'd0;
            sum_reg        <= 20'd0;
            lead_reg       <= 9'sd0;
            tmo_reg        <= 5'd0;
        end
    end
end

assign s_ready      = !busy_reg;
assign s_race_ready = !busy_reg || all_in || !squaring;

assign m_racer  = racer_reg;
assign m_acc    = acc_reg;
assign m_sum    = sum_reg;
assign m_winner = lead_reg > 9'sd0;
assign m_tmo    = tmo_reg;
assign m_valid  = busy_reg && all_in && !squaring && !cancel;

endmodule

`resetall
