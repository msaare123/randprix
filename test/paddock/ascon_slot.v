/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/* pd_ascon with a key slot, as in pd_core. For cocotb_ascon.py */

`timescale 1ns / 1ps
`default_nettype none

module ascon_slot (
    input  wire       clk, rst_n,
    input  wire [1:0] s_cmd_op,
    input  wire       s_cmd_valid,
    input  wire       s_xof_out,
    output wire       s_cmd_ready,
    input  wire       s_stop_valid,
    output wire       s_stop_ready,
    input  wire       s_data_bit, s_data_end, s_data_look, s_data_key, s_data_valid,
    output wire       s_data_ready,
    output wire       m_data_bit, m_data_valid,
    input  wire       m_data_ready,
    output wire [1:0] op,
    output wire       need_data, in_part, can_look, filling, busy, turn, tag_ok
);

wire         slot_copy, slot_d;
wire [4:1]   slot_move;
wire [127:0] slot;

pd_ascon ascon_inst (.slot_old(slot[0]), .*);

latch_shift #(.WIDTH(128)) slot_inst (
    .clk(clk), .rst_n(rst_n), .copy(slot_copy), .move(slot_move), .d(slot_d), .old(slot));

endmodule
