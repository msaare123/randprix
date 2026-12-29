/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * The chip with its I2C bus, for the tests in this folder. The same file is
 * used with the RTL and with the gate-level netlist.
 */

`resetall
`default_nettype none
`timescale 1ns / 1ps

module tb #(
    parameter N_RACERS  = 2     // RTL only
)();

reg         clk;
reg         rst_n;
reg  [7:0]  ui_in;
reg         scl;
reg         sda;        // Level of the wire, with the pull of the chip
wire [7:0]  uo_out;
wire [7:0]  uio_out;
wire [7:0]  uio_oe;
wire        sda_low = uio_oe[1];
wire        irq_low = uio_oe[0];

// The reset of a chip works by its level, but that of the simulation by its
// edge. Two clocks without reset come first, within the first 5 ps. They bring
// the reset inside the chip to 1, so that all of it sees an edge
reg         wake;
reg         wake_clk;

initial begin
    wake     = 1'b1;
    wake_clk = 1'b0;
    repeat (4) #0.001 wake_clk = !wake_clk;
    #0.001 wake = 1'b0;
end

// The pins as the chip sees them. Whatever hangs on a signal that the test can
// write, Verilator works out again at every step, also at those of a ring.
// Behind this process it does so only when a pin changes. A delay in here would
// undo that
reg [11:0]  pins;

initial forever begin
    pins = wake ? {wake_clk, 1'b1, 8'd0, 2'b11} : {clk, rst_n, ui_in, scl, sda};
    @(wake or wake_clk or clk or rst_n or ui_in or scl or sda);
end

tt_um_msaare123_randprix
`ifndef GL_TEST
#(
    .N_RACERS   (N_RACERS)
)
`endif
user_project (
    .clk        (pins[11]),
    .rst_n      (pins[10]),
    .ena        (1'b1),
    .ui_in      (pins[9:2]),
    .uo_out     (uo_out),
    .uio_in     ({5'd0, pins[1:0], 1'b0}),
    .uio_out    (uio_out),
    .uio_oe     (uio_oe)
);

endmodule

`resetall
