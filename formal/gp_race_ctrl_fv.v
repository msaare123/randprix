/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * Proof for gp_race_ctrl, see formal/README.md.
 */

`resetall
`timescale 1ns / 1ps
`default_nettype none

module gp_race_ctrl_fv
(
    input wire          clk,
    input wire          run,
    input wire [   7:0] tmax,
    input wire          s_valid,
    input wire          stopped,
    input wire [  13:0] laps,
    input wire          winner,
    input wire          m_ready
);

reg rst_n = 1'b0;

always @(posedge clk) rst_n <= 1'b1;

wire        s_ready;
wire        start;
wire        clr;
wire [13:0] m_laps;
wire        m_winner;
wire        m_timeout;
wire        m_valid;

gp_race_ctrl
dut (
    .clk        (clk),
    .rst_n      (rst_n),
    .run        (run),
    .tmax       (tmax),
    .s_valid    (s_valid),
    .s_ready    (s_ready),
    .stopped    (stopped),
    .laps       (laps),
    .winner     (winner),
    .start      (start),
    .clr        (clr),
    .m_laps     (m_laps),
    .m_winner   (m_winner),
    .m_timeout  (m_timeout),
    .m_valid    (m_valid),
    .m_ready    (m_ready)
);

localparam [1:0]
    CLEAR = 2'd0,
    RACE  = 2'd1;

wire [1:0]  state;      //= dut.state_reg
wire [9:0]  cnt;        //= dut.cnt_reg

// Clocks since the ring last ran or its trim last changed, stops at 15
reg [3:0]   still_reg;
reg         start_last_reg;
reg [3:0]   still_last_reg;

always @(posedge clk) begin
    if (!rst_n || start || (s_valid && s_ready)) still_reg <= 4'd0;
    else if (still_reg != 4'd15) still_reg <= still_reg + 4'd1;
    start_last_reg <= rst_n && start;
    still_last_reg <= still_reg;
end

// The lap counter is never cleared while the ring runs
wire p_no_clear_in_race = !(start && clr);

// A new trim code is only taken while the ring stands still
wire p_trim_only_when_still = !(s_ready && start);

// The ring rests for 8 clocks before each race, also after a new trim code
wire p_rest_before_race = !start || start_last_reg || still_last_reg >= 4'd7;

// Nothing of a running count goes further
wire p_no_running_count = m_valid || {m_laps, m_winner, m_timeout} == 16'd0;

wire h_state = state != 2'd3;
wire h_clear = state != CLEAR || (cnt <= 10'd7 && clr == (cnt <= 10'd3));
wire h_clr   = state == CLEAR || !clr;
wire h_race  = state != RACE || start;
wire h_still = state != CLEAR || {6'd0, still_reg} >= cnt;

endmodule

`resetall
