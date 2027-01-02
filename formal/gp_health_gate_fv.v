/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * Proof for gp_health_gate, see formal/README.md.
 */

`resetall
`timescale 1ns / 1ps
`default_nettype none

module gp_health_gate_fv
(
    input wire  clk,
    input wire  close,
    input wire  output_fail,
    input wire  s_accept,
    input wire  s_accept_valid,
    input wire  s_spread_warning,
    input wire  s_spread_fail,
    input wire  s_spread_valid,
    input wire  s_race_bit,
    input wire  s_race_timeout,
    input wire  s_race_valid,
    input wire  m_axis_tready
);

reg rst_n = 1'b0;

always @(posedge clk) rst_n <= 1'b1;

wire    s_race_ready;
wire    m_axis_tdata;
wire    m_axis_tvalid;
wire [1:0]  gate_state;
wire    open;
wire    healthy;
wire    health_fail;
wire    tune_fail;
wire    spread_warning;
wire    spread_fail;

gp_health_gate
dut (
    .clk                (clk),
    .rst_n              (rst_n),
    .close              (close),
    .output_fail        (output_fail),
    .s_accept           (s_accept),
    .s_accept_valid     (s_accept_valid),
    .s_spread_warning   (s_spread_warning),
    .s_spread_fail      (s_spread_fail),
    .s_spread_valid     (s_spread_valid),
    .s_race_bit         (s_race_bit),
    .s_race_timeout     (s_race_timeout),
    .s_race_valid       (s_race_valid),
    .s_race_ready       (s_race_ready),
    .m_axis_tdata       (m_axis_tdata),
    .m_axis_tvalid      (m_axis_tvalid),
    .m_axis_tready      (m_axis_tready),
    .state              (gate_state),
    .open               (open),
    .healthy            (healthy),
    .health_fail        (health_fail),
    .tune_fail          (tune_fail),
    .spread_warning     (spread_warning),
    .spread_fail        (spread_fail)
);

localparam [1:0] CLOSED = 2'd0;

wire [1:0]  state;      //= dut.state_reg
wire [5:0]  repeats;    //= dut.repeats_reg
wire        last;       //= dut.last_reg

// Equal bits in a row that have left since the gate opened
reg [6:0]   run_reg;
reg         sent_reg;       // The last of them

always @(posedge clk) begin
    if (!rst_n || !open) begin
        run_reg <= 7'd0;
    end else if (m_axis_tvalid && m_axis_tready) begin
        run_reg  <= (m_axis_tdata == sent_reg ? run_reg : 7'd0) + 7'd1;
        sent_reg <= m_axis_tdata;
    end
end

// Proven for the whole generator in gp_trng_core_fv
wire a_verdict_when_closed = !s_accept_valid || state == CLOSED;

// Bits only leave an open and healthy gate, and none in the clock it closes
wire p_closed_gate_is_silent = !m_axis_tvalid || (open && healthy && !close);

// 61 equal bits in a row never leave
wire p_never_61_equal = run_reg <= 7'd60;

// What gp_cal_ctrl sees as failed is a closed gate, so no other state is hidden
wire p_failed_is_closed = gate_state != 2'd3 || state == CLOSED;

wire h_state   = state != 2'd3;
wire h_healthy = !open || healthy;
wire h_repeats = state == CLOSED || repeats <= 6'd60;
wire h_run     = !open || run_reg == 7'd0 ||
                 (sent_reg == last && run_reg <= {1'b0, repeats});

endmodule

`resetall
