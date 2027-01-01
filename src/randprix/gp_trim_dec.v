/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*!
 * @title Trim decoder
 * Turns a trim code into the 30 select bits of the racer.
 *
 *   sel[14:0]    half A: [3:0] coarse, [6:4] medium, [14:7] choice
 *   sel[29:15]   half B, the same
 *
 * A positive code always widens the gap between the edges. A coarse and a
 * medium stage have opposite effects in the ring, so positive coarse selects
 * stages in half A and positive medium in half B. Codes outside the range give
 * the nearest end.
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module gp_trim_dec (
    //! Trim code, a level
    input  wire signed [ 3:0] trim_coarse,      //! -4 to 4
    input  wire signed [ 3:0] trim_medium,      //! -3 to 3
    input  wire        [15:0] trim_choice,      //! Half A in [7:0]

    //! To the racer
    output wire        [29:0] sel
);

wire [3:0] coarse_a = {trim_coarse >= 4'sd4, trim_coarse >= 4'sd3,
                       trim_coarse >= 4'sd2, trim_coarse >= 4'sd1};
wire [3:0] coarse_b = {trim_coarse <= -4'sd4, trim_coarse <= -4'sd3,
                       trim_coarse <= -4'sd2, trim_coarse <= -4'sd1};

wire [2:0] medium_a = {trim_medium <= -4'sd3, trim_medium <= -4'sd2,
                       trim_medium <= -4'sd1};
wire [2:0] medium_b = {trim_medium >= 4'sd3, trim_medium >= 4'sd2,
                       trim_medium >= 4'sd1};

assign sel = {trim_choice[15:8], medium_b, coarse_b,
              trim_choice[7:0], medium_a, coarse_a};

endmodule

`resetall
