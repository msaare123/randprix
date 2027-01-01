/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*!
 * @title Randprix
 * Top level: the pins, the I2C slave and the random number generator.
 *
 *   ui[1:0]     low bits of the I2C address
 *   ui[2]       inhibit: 1 stops all rings
 *   uo[3:0]     lap clock / 256 of each racer, only in RAW and LAP
 *   uo[4]       a random byte can be read
 *   uo[5]       alarm
 *   uo[7:6]     raw valid and raw bit, only in RAW and LAP
 *   uio[0]      IRQ, open drain
 *   uio[2:1]    SCL and SDA, open drain. A hardware I2C pair of the RP2350
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module tt_um_msaare123_randprix #(
    parameter N_RACERS = 3      //! 1 to 4
)(
    input  wire       clk,
    input  wire       rst_n,
    input  wire       ena,      //! Always 1 while the design is powered

    //! Dedicated pins
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,

    //! Bidirectional pins
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe    //! 1 drives the pin
);

/*! ***************************************************************************
 * sync_2ff: reset starts at once, and ends on clk
 * @title Reset synchroniser
 * ************************************************************************* */
wire rst_sync_n;

sync_2ff
sync_rst_inst (
    .clk    (clk),
    .rst_n  (rst_n),

    // Always 1
    .d      (1'b1),

    // Reset of everything else
    .q      (rst_sync_n)
);

/*! ***************************************************************************
 * sync_2ff: inhibit pin to clk
 * @title Inhibit synchroniser
 * ************************************************************************* */
wire inhibit;

sync_2ff
sync_inhibit_inst (
    .clk    (clk),
    .rst_n  (rst_sync_n),

    // Pin
    .d      (ui_in[2]),

    // To the generator
    .q      (inhibit)
);

/*! ***************************************************************************
 * i2c_slave: the bus
 * ************************************************************************* */
wire        sda_low;
wire        active;
wire [7:0]  wr_data;
wire        wr_valid;
wire        wr_ready;
wire [7:0]  rd_data;
wire        rd_valid;
wire        rd_ready;

i2c_slave
i2c_slave_inst (
    .clk            (clk),
    .rst_n          (rst_sync_n),

    // Lower address bits
    .addr_low       (ui_in[1:0]),

    // Bus pins
    .scl            (uio_in[2]),
    .sda            (uio_in[1]),

    // Bytes to send
    .s_axis_tdata   (rd_data),
    .s_axis_tvalid  (rd_valid),
    .s_axis_tready  (rd_ready),

    // SDA pin
    .sda_low        (sda_low),

    // Transfer in progress
    .active         (active),

    // Written bytes
    .m_axis_tdata   (wr_data),
    .m_axis_tvalid  (wr_valid),
    .m_axis_tready  (wr_ready)
);

/*! ***************************************************************************
 * gp_trng_core: the random number generator
 * ************************************************************************* */
wire                irq_low;
wire                ready;
wire                alarm;
wire                raw_bit;
wire                raw_valid;
wire [N_RACERS-1:0] mon;

gp_trng_core #(
    .N_RACERS           (N_RACERS)
) trng_core_inst (
    .clk                (clk),
    .rst_n              (rst_sync_n),

    // Control
    .inhibit            (inhibit),

    // Transfer in progress
    .active             (active),

    // Written bytes
    .s_wr_axis_tdata    (wr_data),
    .s_wr_axis_tvalid   (wr_valid),
    .s_wr_axis_tready   (wr_ready),

    // Bytes to send
    .m_rd_axis_tdata    (rd_data),
    .m_rd_axis_tvalid   (rd_valid),
    .m_rd_axis_tready   (rd_ready),

    // Status
    .ready              (ready),
    .alarm              (alarm),
    .irq_low            (irq_low),

    // Debug
    .raw_bit            (raw_bit),
    .raw_valid          (raw_valid),
    .mon                (mon)
);

reg [3:0] mon_4;
integer i;

always @* begin
    mon_4 = 4'd0;
    for (i = 0; i < N_RACERS; i = i + 1) mon_4[i] = mon[i];
end

// An open drain pin is only ever pulled low
assign uo_out   = {raw_valid, raw_bit, alarm, ready, mon_4};
assign uio_out = 8'd0;
assign uio_oe   = {6'd0, sda_low, irq_low};

// Pins without a function
wire _unused = &{ena, ui_in[7:3], uio_in[7:3], uio_in[0], 1'b0};

endmodule

`resetall
