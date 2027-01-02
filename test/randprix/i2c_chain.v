/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * i2c_slave, gp_i2c_regs, gp_byte_fifo and gp_shift_reg joined as in the chip,
 * with two racers, for simulation.
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module i2c_chain (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       scl,
    input  wire       sda,
    output wire       sda_low,
    input  wire       bit_data,
    input  wire       bit_valid,
    input  wire [7:0] trim_coarse,
    input  wire [7:0] trim_medium,
    input  wire [31:0] trim_choice,
    output wire [3:0] m_trim_coarse,
    output wire [3:0] m_trim_medium,
    output wire [15:0] m_trim_choice,
    output wire [1:0] m_trim_valid,
    input  wire [1:0] m_trim_ready
);

wire active, wr_valid, wr_ready, rd_valid, rd_ready, rand_valid, rand_ready;
wire byte_valid, byte_ready;
wire [7:0] wr_data, rd_data, rand_data, byte_data;
wire [4:0] level;

i2c_slave slave_inst (
    .clk(clk), .rst_n(rst_n), .addr_low(2'd0), .scl(scl), .sda(sda),
    .s_axis_tdata(rd_data), .s_axis_tvalid(rd_valid), .s_axis_tready(rd_ready),
    .sda_low(sda_low), .active(active),
    .m_axis_tdata(wr_data), .m_axis_tvalid(wr_valid), .m_axis_tready(wr_ready)
);

gp_shift_reg shift_reg_inst (
    .clk(clk), .rst_n(rst_n), .clear(1'b0),
    .s_axis_tdata(bit_data), .s_axis_tvalid(bit_valid),
    .m_axis_tdata(byte_data), .m_axis_tvalid(byte_valid), .m_axis_tready(byte_ready)
);

gp_byte_fifo byte_fifo_inst (
    .clk(clk), .rst_n(rst_n), .clear(1'b0),
    .s_axis_tdata(byte_data), .s_axis_tvalid(byte_valid), .s_axis_tready(byte_ready),
    .m_axis_tdata(rand_data), .m_axis_tvalid(rand_valid), .m_axis_tready(rand_ready),
    .level(level)
);

gp_i2c_regs #(.N_RACERS(2)) regs_inst (
    .clk(clk), .rst_n(rst_n), .active(active),
    .s_wr_axis_tdata(wr_data), .s_wr_axis_tvalid(wr_valid), .s_wr_axis_tready(wr_ready),
    .s_rand_axis_tdata(rand_data), .s_rand_axis_tvalid(rand_valid), .s_rand_axis_tready(rand_ready),
    .usable(2'b11), .health_fail(2'b0), .tune_fail(2'b0), .spread_warning(2'b0),
    .spread_fail(2'b0), .cal_pending(2'b0), .alarm(1'b0),
    .level(level), .lap_time(8'h5A),
    .trim_coarse(trim_coarse), .trim_medium(trim_medium), .trim_choice(trim_choice),
    .m_rd_axis_tdata(rd_data), .m_rd_axis_tvalid(rd_valid), .m_rd_axis_tready(rd_ready),
    .mode(), .racer_sel(), .auto_cal(), .trim_dir(), .enable(), .tmax(),
    .min_laps(), .manual(), .lock(), .irq_low(),
    .m_trim_coarse(m_trim_coarse), .m_trim_medium(m_trim_medium),
    .m_trim_choice(m_trim_choice), .m_trim_valid(m_trim_valid), .m_trim_ready(m_trim_ready),
    .m_cal_racers(), .m_cal_full(), .m_cal_valid()
);

endmodule

`resetall
