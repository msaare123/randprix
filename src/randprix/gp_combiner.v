/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*!
 * @title Combiner
 * XORs the random bits of all open racers into one stream.
 *
 *   open      waits for one bit of every open racer, then takes them together
 *   closed    bits are taken at once and dropped, so the racer goes on
 *   too few   with less than MIN_USABLE open, all bits are dropped
 *
 * Purely combinational, so a racer that closes leaves the XOR in the same
 * clock, and its waiting bit is dropped.
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module gp_combiner #(
    parameter N_RACERS   = 2,       //! 1 to 4
    parameter MIN_USABLE = 3'd1     //! 1 to N_RACERS
)(
    //! Racers that take part, a level per racer
    input  wire [N_RACERS-1:0] open,

    //! Random bits AXIS inputs, one stream per racer
    input  wire [N_RACERS-1:0] s_axis_tdata,
    input  wire [N_RACERS-1:0] s_axis_tvalid,
    output wire [N_RACERS-1:0] s_axis_tready,

    //! Random bits AXIS output, 1 bit per beat. The receiver takes every bit
    output wire                m_axis_tdata,
    output wire                m_axis_tvalid
);

reg [2:0] n_open;
integer     i;

always @* begin
    n_open = 3'd0;
    for (i = 0; i < N_RACERS; i = i + 1) n_open = n_open + {2'd0, open[i]};
end

wire enough   = n_open >= MIN_USABLE;
wire all_here = &(s_axis_tvalid | ~open);

assign s_axis_tready = ~open | {N_RACERS{!enough || all_here}};

assign m_axis_tdata     = m_axis_tvalid && ^(s_axis_tdata & open);
assign m_axis_tvalid    = enough && all_here;

endmodule

`resetall
