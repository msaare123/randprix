/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*!
 * @title Race control
 * Runs one racer: clear, race, hand over the result, and again.
 *
 *   CLEAR    start is 0 for at least 8 clocks, clr is 1 for the first 4.
 *            Waits here for run
 *   RACE     start is 1 until the ring has stopped or the timeout expires
 *   RESULT   the result waits until it is taken. The stopped ring is left
 *            alone meanwhile, because it holds the lap count
 *
 * A race that times out gives a result with timeout = 1 and the rest 0. Its
 * ring is stopped at once.
 *
 * A new trim code is taken only in CLEAR, and starts CLEAR again: the change
 * can send a glitch round the ring, which the lap counter might count.
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module gp_race_ctrl (
    input  wire        clk,
    input  wire        rst_n,

    //! Settings, levels that may change at any time
    input  wire        run,     //! 0 discards the race, but not a result
    input  wire [ 7:0] tmax,    //! Timeout in units of 4 clocks

    //! New trim code, handshake only. The code itself does not come here
    input  wire        s_valid,
    output wire        s_ready,

    //! From stop_det, a level
    input  wire        stopped,

    //! From the racer, not synchronous to clk. Steady while stopped is 1
    input  wire [13:0] laps,
    input  wire        winner,

    //! To the racer, levels straight from flip-flops
    output wire        start,
    output wire        clr,

    //! Result output, one beat per race. After a timeout the rest is 0, and
    //! all is 0 while no result waits, so that a running count goes no further
    output wire [13:0] m_laps,
    output wire        m_winner,
    output wire        m_timeout,
    output wire        m_valid,
    input  wire        m_ready
);

localparam [1:0] STATE_CLEAR  = 2'd0;       // Ring still, counter being cleared
localparam [1:0] STATE_RACE   = 2'd1;       // Ring running
localparam [1:0] STATE_RESULT = 2'd2;       // Result waits to be taken

reg [1:0]   state_reg;
reg [9:0]   cnt_reg;    //! Clocks in this state, stops at 7 in CLEAR
reg         start_reg;
reg         clr_reg;
reg         timeout_reg;

wire ring_result = m_valid && !timeout_reg;

wire expired = {1'b0, cnt_reg} + 11'd1 >= {1'b0, tmax, 2'b00};

always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
        state_reg   <= STATE_CLEAR;
        cnt_reg     <= 10'd0;
        start_reg   <= 1'b0;
        clr_reg     <= 1'b1;
        timeout_reg <= 1'b0;
    end else begin
        cnt_reg <= cnt_reg + 10'd1;

        case (state_reg)
            STATE_CLEAR: begin
                if (cnt_reg == 10'd3) clr_reg <= 1'b0;
                if (cnt_reg == 10'd7) begin
                    cnt_reg <= cnt_reg;
                    if (run) begin
                        state_reg <= STATE_RACE;
                        cnt_reg   <= 10'd0;
                        start_reg <= 1'b1;
                    end
                end
                if (s_valid) begin
                    state_reg <= STATE_CLEAR;
                    cnt_reg   <= 10'd0;
                    start_reg <= 1'b0;
                    clr_reg   <= 1'b1;
                end
            end
            STATE_RACE: begin
                if (!run) begin
                    state_reg <= STATE_CLEAR;
                    cnt_reg   <= 10'd0;
                    start_reg <= 1'b0;
                    clr_reg   <= 1'b1;
                end else if (stopped || expired) begin
                    state_reg   <= STATE_RESULT;
                    start_reg   <= stopped;
                    timeout_reg <= !stopped;
                end
            end
            default: begin  // STATE_RESULT
                if (m_ready) begin
                    state_reg <= STATE_CLEAR;
                    cnt_reg   <= 10'd0;
                    start_reg <= 1'b0;
                    clr_reg   <= 1'b1;
                end
            end
        endcase
    end
end

assign start    = start_reg;
assign clr      = clr_reg;
assign s_ready  = state_reg == STATE_CLEAR;
assign m_valid  = state_reg == STATE_RESULT;

assign m_laps       = ring_result ? laps : 14'd0;
assign m_winner     = ring_result && winner;
assign m_timeout    = m_valid && timeout_reg;

endmodule

`resetall
