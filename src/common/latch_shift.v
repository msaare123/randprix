/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*!
 * @title Latch shift register
 * Shift register made of latches, a third smaller than one of flip-flops. It
 * needs no delay cells for hold time, because a latch only opens when the one
 * before it has closed.
 *
 *   groups   GROUP bits each, bit 0 leaves first. Every group has one spare
 *            latch at its end
 *   phase 0  the spare latch copies the lowest bit of its group
 *   1..GROUP the bits move down one after another, the lowest first. In the
 *            last phase the highest takes the spare copy of the next group
 *
 *            d --> [3][2][1][0] spare --> [3][2][1][0] spare
 *
 * Every phase is one clock. A phase asked for in one clock happens in the first
 * half of the next.
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module latch_shift #(
    parameter WIDTH = 64,
    parameter GROUP = 4         //! Bits per spare latch
)(
    input  wire             clk,
    input  wire             rst_n,

    //! Phases. copy is phase 0, a gated clock that all registers share. It
    //! does no harm to one that stands still. move asks for phases 1 to GROUP
    input  wire             copy,
    input  wire [  GROUP:1] move,

    //! New highest bit, still while the last phase happens
    input  wire             d,

    //! All bits as they were before the shift, only while the last phase
    //! happens. Bit 0 already from phase 1 on
    /* verilator lint_off UNOPTFLAT */  // Neighbours never open together
    output wire [WIDTH-1:0] old
    /* verilator lint_on UNOPTFLAT */
);

localparam GROUPS = (WIDTH + GROUP - 1) / GROUP;

wire [ WIDTH-1:0]   bits;
wire [GROUPS-1:0]   spare;
wire [   GROUP:1]   open;

genvar i;

generate
    for (i = 1; i <= GROUP; i = i + 1) begin : g_gate
        clock_gate gate_inst (
            // Clock
            .clk    (clk),

            // Asked for in the clock before
            .en     (move[i]),

            // Opens one latch of every group
            .gclk   (open[i])
        );
    end

    for (i = 0; i < GROUPS; i = i + 1) begin : g_spare
        latch spare_inst (
            // Reset
            .rst_n  (rst_n),

            // Phase 0
            .gate   (copy),

            // Lowest bit of the group
            .d      (bits[i*GROUP]),
            .q      (spare[i])
        );
    end

    for (i = 0; i < WIDTH; i = i + 1) begin : g_bit
        wire next;

        latch bit_inst (
            // Reset
            .rst_n  (rst_n),

            // The highest bit moves in the last phase, also in a short group
            .gate   (open[i == WIDTH - 1 ? GROUP : i % GROUP + 1]),

            // Bit above
            .d      (next),
            .q      (bits[i])
        );

        if (i == WIDTH - 1) begin : g_top
            assign next = d;
        end else if (i % GROUP == GROUP - 1) begin : g_high
            assign next = spare[(i+1)/GROUP];
        end else begin : g_low
            assign next = bits[i+1];
        end

        // By the last phase the other bits have moved down by one
        if (i % GROUP == 0) begin : g_first
            assign old[i] = spare[i/GROUP];
        end else begin : g_moved
            assign old[i] = bits[i-1];
        end
    end
endgenerate

endmodule

`resetall
