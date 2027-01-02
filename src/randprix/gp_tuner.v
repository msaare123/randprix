/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*!
 * @title Trim tuner
 * Searches a trim for one racer: measure, decide, step, and again.
 *
 *   accepted              the search ends with a pass
 *   same edge has won     one step against it, also the first time with a new
 *                         pattern. Coarse if the races are very short
 *   other edge, or no     the next choice pattern, with the same coarse and
 *   step left             medium steps
 *   all patterns used     the search ends with a failure
 *
 * A full search starts with the next pattern too, so never twice with the same.
 *
 * No trim is stored here: a step starts from the code that the racer uses. The
 * result of [gp_stats] waits until the racer has taken the new code.
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module gp_tuner #(
    parameter PATTERNS     = 7'd64,         //! Per search, the first included
    parameter COARSE_BELOW = 20'd31744,     //! Sum that asks for a coarse step
    parameter STOP_TMO     = 5'd9,          //! Timeouts for a medium step
    parameter COARSE_MAX   = 4'sd4,
    parameter MEDIUM_MAX   = 4'sd3,
    parameter LFSR_SEED    = 16'hACE1,
    parameter LFSR_TAPS    = 16'hB400       //! X^16 + x^14 + x^13 + x^11 + 1
)(
    input  wire               clk,
    input  wire               rst_n,

    //! Control, levels
    input  wire               cancel,           //! 1 ends it without a verdict
    input  wire               trim_dir,         //! 1 turns the direction round

    //! Search request input
    input  wire               s_full,           //! 0 = start from present trim
    input  wire               s_valid,
    output wire               s_ready,

    //! Trim code in use by the racer, a level
    input  wire signed [ 3:0] trim_coarse,
    input  wire signed [ 3:0] trim_medium,
    input  wire        [15:0] trim_choice,

    //! New trim code output. Withdrawn by cancel
    output wire signed [ 3:0] m_trim_coarse,
    output wire signed [ 3:0] m_trim_medium,
    output wire        [15:0] m_trim_choice,
    output wire               m_trim_valid,
    input  wire               m_trim_ready,

    //! Measurement request output, handshake only
    output wire               m_meas_valid,
    input  wire               m_meas_ready,

    //! Result input
    input  wire               s_res_accept,     //! Meets the accept limits
    input  wire        [19:0] s_res_sum,
    input  wire               s_res_winner,     //! Edge that has won most races
    input  wire        [ 4:0] s_res_tmo,
    input  wire               s_res_valid,
    output wire               s_res_ready,

    //! Verdict output. Always taken, so no ready
    output wire               m_pass,
    output wire               m_valid
);

localparam [1:0] STATE_IDLE    = 2'd0;
localparam [1:0] STATE_FIRST   = 2'd1;      // Sets the start of a full search
localparam [1:0] STATE_MEASURE = 2'd2;      // Asks for a measurement
localparam [1:0] STATE_DECIDE  = 2'd3;      // Waits for its result, and acts

reg [ 1:0]  state_reg;
reg [15:0]  lfsr_reg;           //! Never restarted: new patterns each time
reg [ 6:0]  patterns_reg;       //! Patterns used in this search
reg         last_reg;           //! Direction of the last step
reg         last_valid_reg;     //! 0 = first measurement with this pattern

// The edge that has won most races shows the direction: 1 steps down
wire down = s_res_winner ^ trim_dir;

wire signed [3:0] step = down ? -4'sd1 : 4'sd1;

wire coarse_end = trim_coarse == (down ? -COARSE_MAX : COARSE_MAX);
wire medium_end = trim_medium == (down ? -MEDIUM_MAX : MEDIUM_MAX);
wire far        = s_res_sum < COARSE_BELOW && s_res_tmo < STOP_TMO;
wire use_coarse = far && !coarse_end;
wire can_step   = (use_coarse || !medium_end)
                  && (!last_valid_reg || last_reg == down);

wire [15:0] lfsr_next = {1'b0, lfsr_reg[15:1]}
                        ^ (lfsr_reg[0] ? LFSR_TAPS : 16'd0);

wire first   = state_reg == STATE_FIRST;
wire result  = state_reg == STATE_DECIDE && s_res_valid && !cancel;
wire give_up = !can_step && patterns_reg == PATTERNS;
wire go_on   = result && !s_res_accept && !give_up;

wire new_pattern = first || !can_step;

always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
        state_reg      <= STATE_IDLE;
        lfsr_reg       <= LFSR_SEED;
        patterns_reg   <= 7'd0;
        last_reg       <= 1'b0;
        last_valid_reg <= 1'b0;
    end else begin
        case (state_reg)
            STATE_IDLE: begin
                patterns_reg   <= 7'd1;
                last_valid_reg <= 1'b0;
                if (s_valid) begin
                    state_reg <= s_full ? STATE_FIRST : STATE_MEASURE;
                end
            end
            STATE_FIRST: begin
                if (m_trim_ready) state_reg <= STATE_MEASURE;
            end
            STATE_MEASURE: begin
                if (m_meas_ready) state_reg <= STATE_DECIDE;
            end
            default: begin  // STATE_DECIDE
                if (m_valid) begin
                    state_reg <= STATE_IDLE;
                end else if (go_on && m_trim_ready) begin
                    state_reg      <= STATE_MEASURE;
                    last_reg       <= down;
                    last_valid_reg <= can_step;
                    if (!can_step) patterns_reg <= patterns_reg + 7'd1;
                end
            end
        endcase

        if (m_trim_valid && m_trim_ready && new_pattern) begin
            lfsr_reg <= lfsr_next;
        end

        if (cancel) state_reg <= STATE_IDLE;
    end
end

assign s_ready      = state_reg == STATE_IDLE;
assign s_res_ready  = m_valid || (go_on && m_trim_ready);

assign m_trim_coarse    = first ? 4'sd0 :
                          can_step && use_coarse ? trim_coarse + step
                                                 : trim_coarse;
assign m_trim_medium    = first ? 4'sd0 :
                          can_step && !use_coarse ? trim_medium + step
                                                  : trim_medium;
assign m_trim_choice    = new_pattern ? lfsr_next : trim_choice;
assign m_trim_valid     = (first && !cancel) || go_on;

assign m_meas_valid = state_reg == STATE_MEASURE && !cancel;

assign m_pass   = s_res_accept;
assign m_valid  = result && (s_res_accept || give_up);

endmodule

`resetall
