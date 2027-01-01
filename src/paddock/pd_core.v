/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*!
 * @title Paddock
 * Paddock, the crypto device, without its I2C slave and pins.
 *
 *   I2C bytes <--> pd_ctrl <--> pd_ascon <--> latch_shift x 2, the key slots
 *                     ^
 *   random bits ------/
 *
 * The slots have no way out but into [pd_ascon].
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module pd_core (
    input  wire       clk,
    input  wire       rst_n,

    //! Transfer in progress, a level from [i2c_slave]
    input  wire       active,

    //! Written bytes AXIS input
    input  wire [7:0] s_wr_axis_tdata,
    input  wire       s_wr_axis_tvalid,
    output wire       s_wr_axis_tready,

    //! Bytes to send AXIS output
    output wire [7:0] m_rd_axis_tdata,
    output wire       m_rd_axis_tvalid,
    input  wire       m_rd_axis_tready,

    //! Random bits AXIS input, 1 bit per beat
    input  wire       s_rand_axis_tdata,
    input  wire       s_rand_axis_tvalid,
    output wire       s_rand_axis_tready,
    input  wire       alarm,    //! Level: too few healthy racers

    //! IRQ pin, open drain: 1 pulls it low
    output wire       irq_low
);

localparam GROUP = 4;       // Bits per spare latch, see latch_shift

/*! ***************************************************************************
 * pd_ctrl: registers and control
 * ************************************************************************* */
wire [1:0]  cmd_op;
wire        cmd_valid;
wire        xof_out;
wire        cmd_ready;
wire        stop_valid;
wire        stop_ready;

// Data to the core
wire in_bit;
wire in_end;
wire in_look;
wire in_key;
wire slot;      //! The one in use
wire in_valid;
wire in_ready;

// Data from the core
wire out_bit;
wire out_valid;
wire out_ready;

wire [1:0]  op;
wire        need_data;
wire        in_part;
wire        can_look;
wire        filling;
wire        busy;
wire        turn;
wire        tag_ok;

pd_ctrl
ctrl_inst (
    .clk                (clk),
    .rst_n              (rst_n),

    // Transfer in progress
    .active             (active),

    // Written bytes
    .s_wr_axis_tdata    (s_wr_axis_tdata),
    .s_wr_axis_tvalid   (s_wr_axis_tvalid),

    // Bytes to send
    .m_rd_axis_tdata    (m_rd_axis_tdata),
    .m_rd_axis_tvalid   (m_rd_axis_tvalid),
    .m_rd_axis_tready   (m_rd_axis_tready),

    // Random bits
    .s_rand_axis_tdata  (s_rand_axis_tdata),
    .s_rand_axis_tvalid (s_rand_axis_tvalid),
    .s_rand_axis_tready (s_rand_axis_tready),
    .alarm              (alarm),

    // IRQ pin
    .irq_low            (irq_low),

    // Start and stop
    .m_cmd_op           (cmd_op),
    .m_cmd_valid        (cmd_valid),
    .m_cmd_ready        (cmd_ready),
    .m_xof_out          (xof_out),
    .m_stop_valid       (stop_valid),
    .m_stop_ready       (stop_ready),

    // Data to the core
    .m_data_bit         (in_bit),
    .m_data_end         (in_end),
    .m_data_look        (in_look),
    .m_data_key         (in_key),
    .m_data_valid       (in_valid),
    .m_data_ready       (in_ready),

    // Data from the core
    .s_data_bit         (out_bit),
    .s_data_valid       (out_valid),
    .s_data_ready       (out_ready),

    // Slot in use
    .slot               (slot),

    // State of the core
    .op                 (op),
    .need_data          (need_data),
    .in_part            (in_part),
    .can_look           (can_look),
    .filling            (filling),
    .busy               (busy),
    .turn               (turn),
    .tag_ok             (tag_ok)
);

// Every written byte is taken at once
assign s_wr_axis_tready = 1'b1;

/*! ***************************************************************************
 * pd_ascon: all of Ascon
 * ************************************************************************* */
wire            slot_copy;
wire [GROUP:1]  slot_move;
wire            slot_d;
wire [    1:0]  lowest;     //! Lowest bit of each

pd_ascon #(
    .GROUP          (GROUP)
) ascon_inst (
    .clk            (clk),
    .rst_n          (rst_n),

    // Start
    .s_cmd_op       (cmd_op),
    .s_cmd_valid    (cmd_valid),
    .s_cmd_ready    (cmd_ready),
    .s_xof_out      (xof_out),

    // Stop
    .s_stop_valid   (stop_valid),
    .s_stop_ready   (stop_ready),

    // Data to the core
    .s_data_bit     (in_bit),
    .s_data_end     (in_end),
    .s_data_look    (in_look),
    .s_data_key     (in_key),
    .s_data_valid   (in_valid),
    .s_data_ready   (in_ready),

    // Data from the core
    .m_data_bit     (out_bit),
    .m_data_valid   (out_valid),
    .m_data_ready   (out_ready),

    // Key slot
    .slot_copy      (slot_copy),
    .slot_move      (slot_move),
    .slot_d         (slot_d),
    .slot_old       (lowest[slot]),

    // State
    .op             (op),
    .need_data      (need_data),
    .in_part        (in_part),
    .can_look       (can_look),
    .filling        (filling),
    .busy           (busy),
    .turn           (turn),
    .tag_ok         (tag_ok)
);

/*! ***************************************************************************
 * latch_shift: the two key slots. Only the one in use moves
 * @title Key slot
 * ************************************************************************* */
genvar i;

generate
for (i = 0; i < 2; i = i + 1) begin : g_slot
    /* verilator lint_off UNUSEDSIGNAL */  // Only the lowest bit leaves a slot
    wire [127:0] bits;
    /* verilator lint_on UNUSEDSIGNAL */

    assign lowest[i] = bits[0];

    latch_shift #(
        .WIDTH  (128),
        .GROUP  (GROUP)
    ) slot_inst (
        // Clock and reset
        .clk    (clk),
        .rst_n  (rst_n),

        // Phases, those of the core
        .copy   (slot_copy),
        .move   (slot == i ? slot_move : {GROUP{1'b0}}),

        // New bit, or the lowest again
        .d      (slot_d),

        // Old bits
        .old    (bits)
    );
end
endgenerate

endmodule

`resetall
