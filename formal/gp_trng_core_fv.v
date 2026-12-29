/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * Proof for gp_trng_core of the assumption that gp_health_gate_fv makes, see
 * formal/README.md. The rings give any laps.
 */

`resetall
`timescale 1ns / 1ps
`default_nettype none

module gp_trng_core_fv #
(
    parameter N_RACERS  = 2
)
(
    input wire          clk,
    input wire          inhibit,
    input wire          active,
    input wire [   7:0] s_wr_axis_tdata,
    input wire          s_wr_axis_tvalid,
    input wire          m_rd_axis_tready,
    input wire          m_rand_axis_tready
);

reg rst_n = 1'b0;

always @(posedge clk) rst_n <= 1'b1;

gp_trng_core #(
    .N_RACERS           (N_RACERS)
) dut (
    .clk                (clk),
    .rst_n              (rst_n),
    .inhibit            (inhibit),
    .active             (active),
    .s_wr_axis_tdata    (s_wr_axis_tdata),
    .s_wr_axis_tvalid   (s_wr_axis_tvalid),
    .m_rd_axis_tready   (m_rd_axis_tready),
    .m_rand_axis_tready (m_rand_axis_tready)
);

localparam [1:0] SEARCH = 2'd2;

wire [           1:0]   cal_state;      //= dut.cal_ctrl_inst.state_reg
wire [           1:0]   cal_racer;      //= dut.cal_ctrl_inst.racer_reg
wire [  N_RACERS-1:0]   verdict;        //= dut.g_gate[*].health_gate_inst.s_accept_valid
wire [N_RACERS*2-1:0]   gate_state;     //= dut.g_gate[*].health_gate_inst.state_reg

wire [N_RACERS-1:0] wrong_verdict;  // It came to a gate that is not closed
wire [N_RACERS-1:0] wrong_search;   // The racer is tuned with its gate open

genvar i;

generate
for (i = 0; i < N_RACERS; i = i + 1) begin : g_racer
    wire closed = gate_state[2*i+:2] == 2'd0;

    assign wrong_verdict[i] = verdict[i] && !closed;
    assign wrong_search[i]  = cal_state == SEARCH && cal_racer == i && !closed;
end
endgenerate

// A verdict only comes to a closed gate
wire p_verdict_when_closed = !(|wrong_verdict);

// The gate stays closed for as long as its racer is being tuned
wire h_search = !(|wrong_search);

endmodule

`resetall
