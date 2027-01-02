/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*!
 * @title Health gate
 * Lets the random bits of one racer through while the racer is healthy.
 *
 *   CLOSED    after reset, close or a failure. Bits are neither tested nor sent
 *   TESTING   the racer has passed a measurement. 1024 clean bits are needed
 *   OPEN      bits are sent, and every one is still tested
 *
 *   repetition   fails when a bit comes 61 times in a row. A timeout counts as
 *                a repeat, or a racer without bits would stall the others
 *   proportion   fails when the first bit of a window of 1024 comes 793 times
 *   pattern      fails at the end of a window if 793 bits were equal to the
 *                bit two before them, or if 793 were not
 *   spread       warns or fails after two results in a row past the limit
 *
 * The bit that completes a failure is not sent. Only an accepted measurement
 * clears the flags.
 *
 * The racer is healthy from the first time its gate opens until a failure or a
 * rejected measurement. Closing the gate alone does not change that.
 *
 * A second use is the test of the combined bits. It needs only health_fail.
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module gp_health_gate #(
    //! Limits for 0.5 bit of entropy per bit
    parameter REPEAT_MAX     = 6'd61,       //! Times in a row that fail
    parameter PROPORTION_MAX = 10'd793,     //! Times in 1024 that fail
    parameter PATTERN_MIN    = 10'd231      //! 1024 - PROPORTION_MAX
)(
    input  wire       clk,
    input  wire       rst_n,

    //! Control, a level: 1 closes the gate, but is no failure
    input  wire       close,

    //! Control, a level: 1 is a failure if the gate is open
    input  wire       output_fail,

    //! Verdict of a calibration. Always taken, so no ready
    input  wire       s_accept,
    input  wire       s_accept_valid,

    //! Spread check result input. Always taken, so no ready
    input  wire       s_spread_warning,
    input  wire       s_spread_fail,
    input  wire       s_spread_valid,

    //! Race result input, one beat per race
    input  wire       s_race_bit,           //! The bit laps[1]
    input  wire       s_race_timeout,       //! 1 = there is no bit
    input  wire       s_race_valid,
    output wire       s_race_ready,

    //! Random bits AXIS output, 1 bit per beat. Withdrawn when the gate closes
    output wire       m_axis_tdata,
    output wire       m_axis_tvalid,
    input  wire       m_axis_tready,

    //! State and flags, levels
    output wire [1:0] state,                //! Also shows a failure
    output wire       open,
    output wire       healthy,
    output wire       health_fail,
    output wire       tune_fail,
    output wire       spread_warning,
    output wire       spread_fail
);

localparam [1:0] STATE_CLOSED  = 2'd0;
localparam [1:0] STATE_TESTING = 2'd1;      // Counts the first 1024 bits
localparam [1:0] STATE_OPEN    = 2'd2;
localparam [1:0] STATE_FAILED  = 2'd3;      // Only in the output

reg [1:0]   state_reg;
reg         last_reg;           //! The bit before
reg         before_reg;         //! And the one before that
reg [5:0]   repeats_reg;        //! Times in a row it has come, or a timeout
reg [9:0]   position_reg;       //! Bits of the window so far
reg         first_reg;          //! First bit of the window
reg [9:0]   count_reg;          //! Times it has come in the window
reg [9:0]   same_reg;           //! Bits equal to the one two before
reg         warned_reg;         //! The last spread result was past the limit
reg         failed_reg;
reg         healthy_reg;
reg         health_fail_reg;
reg         tune_fail_reg;
reg         spread_warning_reg;
reg         spread_fail_reg;

wire failed_out = output_fail && open && !close;
wire testing    = state_reg != STATE_CLOSED && !close && !failed_out;
wire race       = s_race_valid && testing;
wire new_bit    = race && !s_race_timeout;
wire in_window  = |position_reg;

wire        repeated = s_race_timeout || s_race_bit == last_reg;
wire [5:0]  repeats  = (repeated ? repeats_reg : 6'd0) + 6'd1;
wire [9:0] count   = (in_window ? count_reg : 10'd0)
                     + {9'd0, !in_window || s_race_bit == first_reg};

// All 1024 equal gives 0, which fails as well
wire [9:0] same    = (in_window ? same_reg : 10'd0)
                     + {9'd0, s_race_bit == before_reg};
wire       pattern = (&position_reg)
                     && (same >= PROPORTION_MAX || same <= PATTERN_MIN);

wire bad = repeats >= REPEAT_MAX
           || (new_bit && (count >= PROPORTION_MAX || pattern));

wire beat    = race && s_race_ready;
wire checked = s_spread_valid && open && testing && !(beat && bad);

always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
        state_reg          <= STATE_CLOSED;
        last_reg           <= 1'b0;
        before_reg         <= 1'b0;
        repeats_reg        <= 6'd0;
        position_reg       <= 10'd0;
        first_reg          <= 1'b0;
        count_reg          <= 10'd0;
        same_reg           <= 10'd0;
        warned_reg         <= 1'b0;
        failed_reg         <= 1'b0;
        healthy_reg        <= 1'b0;
        health_fail_reg    <= 1'b0;
        tune_fail_reg      <= 1'b0;
        spread_warning_reg <= 1'b0;
        spread_fail_reg    <= 1'b0;
    end else begin
        if (beat) begin
            repeats_reg <= repeats;
            if (new_bit) begin
                last_reg     <= s_race_bit;
                before_reg   <= last_reg;
                position_reg <= position_reg + 10'd1;
                count_reg    <= count;
                same_reg     <= same;
                if (!in_window) first_reg <= s_race_bit;
            end

            if (bad) begin
                state_reg       <= STATE_CLOSED;
                healthy_reg     <= 1'b0;
                health_fail_reg <= 1'b1;
            end else if (new_bit && (&position_reg)) begin
                state_reg   <= STATE_OPEN;
                healthy_reg <= 1'b1;
            end
        end

        if (checked) begin
            warned_reg <= s_spread_warning;
            failed_reg <= s_spread_fail;
            if (s_spread_fail && failed_reg) begin
                state_reg       <= STATE_CLOSED;
                healthy_reg     <= 1'b0;
                spread_fail_reg <= 1'b1;
            end else if (s_spread_warning && warned_reg) begin
                spread_warning_reg <= 1'b1;
            end
        end

        if (failed_out) begin
            state_reg       <= STATE_CLOSED;
            healthy_reg     <= 1'b0;
            health_fail_reg <= 1'b1;
        end

        if (close) begin
            state_reg <= STATE_CLOSED;
        end else if (s_accept_valid && !s_accept) begin
            healthy_reg   <= 1'b0;
            tune_fail_reg <= 1'b1;
        end else if (s_accept_valid) begin
            state_reg          <= STATE_TESTING;
            repeats_reg        <= 6'd0;
            position_reg       <= 10'd0;
            warned_reg         <= 1'b0;
            failed_reg         <= 1'b0;
            health_fail_reg    <= 1'b0;
            tune_fail_reg      <= 1'b0;
            spread_warning_reg <= 1'b0;
            spread_fail_reg    <= 1'b0;
        end
    end
end

// A failed search comes after the failure, and needs no repair by itself
wire repair = (health_fail_reg || spread_fail_reg) && !tune_fail_reg;

assign state            = repair ? STATE_FAILED : state_reg;
assign open             = state_reg == STATE_OPEN;
assign healthy          = healthy_reg;
assign health_fail      = health_fail_reg;
assign tune_fail        = tune_fail_reg;
assign spread_warning   = spread_warning_reg;
assign spread_fail      = spread_fail_reg;

assign m_axis_tdata     = s_race_bit;
assign m_axis_tvalid    = new_bit && open && !bad;

assign s_race_ready = !m_axis_tvalid || m_axis_tready;

endmodule

`resetall
