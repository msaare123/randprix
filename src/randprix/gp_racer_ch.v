/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*!
 * @title Racer channel
 * One racer channel: the ring, its trim and its control.
 *
 *   trim code --> gp_trim_dec --> racer --> gp_stop_det --> gp_race_ctrl
 *                                   ^                      |      |
 *                                   +----- start, clr -----+   result
 *
 * The receiver takes laps[1] as the random bit, never laps[0]. The lowest bit
 * is biased, because the last lap is not always counted.
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module gp_racer_ch (
    input  wire               clk,
    input  wire               rst_n,

    //! Settings, levels that may change at any time
    input  wire               run,          //! 0 discards the race
    input  wire        [ 7:0] tmax,         //! Timeout in units of 4 clocks

    //! New trim code input. Taken only while the ring is stopped
    input  wire signed [ 3:0] s_coarse,     //! -4 to 4
    input  wire signed [ 3:0] s_medium,     //! -3 to 3
    input  wire        [15:0] s_choice,     //! Half A in [7:0]
    input  wire               s_valid,
    output wire               s_ready,

    //! Trim code in use, a level
    output wire signed [ 3:0] trim_coarse,
    output wire signed [ 3:0] trim_medium,
    output wire        [15:0] trim_choice,

    //! Result output, one beat per race. After a timeout the rest is 0
    output wire        [13:0] m_laps,
    output wire               m_winner,
    output wire               m_timeout,
    output wire               m_valid,
    input  wire               m_ready,

    //! For the lap timer
    output wire               racing,       //! Start of the ring, a level
    output wire               lap_512,      //! Lap 512, not synchronous to clk

    //! Debug: lap clock / 256, not synchronous to clk
    output wire               mon
);

// The trim code in use
reg signed [ 3:0]   coarse_reg;
reg signed [ 3:0]   medium_reg;
reg        [15:0]   choice_reg;

always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
        coarse_reg <= 4'sd0;
        medium_reg <= 4'sd0;
        choice_reg <= 16'd0;
    end else if (s_valid && s_ready) begin
        coarse_reg <= s_coarse;
        medium_reg <= s_medium;
        choice_reg <= s_choice;
    end
end

assign trim_coarse  = coarse_reg;
assign trim_medium  = medium_reg;
assign trim_choice  = choice_reg;

/*! ***************************************************************************
 * gp_trim_dec: trim code to select bits
 * ************************************************************************* */
wire [29:0] sel;

gp_trim_dec
trim_dec_inst (
    // Trim code
    .trim_coarse (trim_coarse),
    .trim_medium (trim_medium),
    .trim_choice (trim_choice),

    // To the racer
    .sel    (sel)
);

/*! ***************************************************************************
 * racer: the ring and its lap counter, a macro
 * @title Racer
 * ************************************************************************* */
wire        start;
wire        clr;
wire [13:0] laps;
wire        winner;

/* verilator lint_off PINMISSING */  // The layout connects the power pins
racer
racer_inst (
    // Race control
    .start  (start),
    .clr    (clr),

    // Trim
    .sel    (sel),

    // Result, not synchronous to clk
    .laps   (laps),
    .winner (winner),
    .mon    (mon)
);
/* verilator lint_on PINMISSING */

assign racing   = start;
assign lap_512  = laps[9];

/*! ***************************************************************************
 * gp_stop_det: tells when the ring has stopped
 * ************************************************************************* */
wire stopped;

gp_stop_det
stop_det_inst (
    .clk            (clk),
    .rst_n          (rst_n),

    // Control
    .start          (start),

    // From the racer
    .laps_async     (laps[4:0]),

    // To race_ctrl
    .stopped        (stopped)
);

/*! ***************************************************************************
 * gp_race_ctrl: clear, race, and hand over the result
 * ************************************************************************* */
gp_race_ctrl
race_ctrl_inst (
    .clk        (clk),
    .rst_n      (rst_n),

    // Settings
    .run        (run),
    .tmax       (tmax),

    // New trim code
    .s_valid    (s_valid),
    .s_ready    (s_ready),

    // From stop_det
    .stopped    (stopped),

    // From the racer
    .laps       (laps),
    .winner     (winner),

    // To the racer
    .start      (start),
    .clr        (clr),

    // Result
    .m_laps     (m_laps),
    .m_winner   (m_winner),
    .m_timeout  (m_timeout),
    .m_valid    (m_valid),
    .m_ready    (m_ready)
);

endmodule

`resetall
