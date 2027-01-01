/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*!
 * @title Limits
 * Compares one measurement with the accept, warning and fail limits.
 *
 *   accept    the racer may be used with its present trim
 *   warning   past the warning limit
 *   fail      past the fail limit, and so past the warning limit too
 *
 * A higher min_laps demands longer races. No level is weaker than 0.
 * [gp_stats] stops its sums past these limits: at 16,384, 786,432 and 31.
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module gp_limits #(
    //! Smallest acc
    parameter ACC_ACCEPT     = 15'd12750,
    parameter ACC_WARNING    = 15'd6272,
    parameter ACC_FAIL       = 15'd4608,

    //! Largest tmo
    parameter TMO_ACCEPT     = 5'd8,
    parameter TMO_WARNING    = 5'd8,
    parameter TMO_FAIL       = 5'd16,

    //! Range of sum, 256 times the average laps, for min_laps 3, 2, 1 and 0
    parameter SUM_ACCEPT_MIN = {20'd512000, 20'd435200, 20'd332800, 20'd245800},
    parameter SUM_ACCEPT_MAX = {20'd768000, 20'd768000, 20'd768000, 20'd563200},
    parameter SUM_WARNING    = {20'd401920, 20'd341760, 20'd261376, 20'd193000},
    parameter SUM_FAIL       = {20'd363008, 20'd308480, 20'd236032, 20'd174300}
)(
    //! Setting, a level
    input  wire [ 1:0] min_laps,

    //! Measurement of 256 races
    input  wire [14:0] acc,
    input  wire [19:0] sum,
    input  wire [ 4:0] tmo,

    //! Verdict
    output wire        accept,
    output wire        warning,
    output wire        fail
);

wire [19:0] accept_min  = SUM_ACCEPT_MIN[20*min_laps+:20];
wire [19:0] accept_max  = SUM_ACCEPT_MAX[20*min_laps+:20];
wire [19:0] warning_min = SUM_WARNING[20*min_laps+:20];
wire [19:0] fail_min    = SUM_FAIL[20*min_laps+:20];

assign accept  = acc >= ACC_ACCEPT && sum >= accept_min && sum <= accept_max
                 && tmo <= TMO_ACCEPT;
assign warning  = acc < ACC_WARNING || sum < warning_min || tmo > TMO_WARNING;
assign fail     = acc < ACC_FAIL || sum < fail_min || tmo > TMO_FAIL;

endmodule

`resetall
