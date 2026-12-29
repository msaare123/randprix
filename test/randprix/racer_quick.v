/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * Racer with ready-made results, for tests that need many thousands of races.
 * It has the ports of macro/racer/racer.v, but runs no laps.
 *
 *   start = 1   the count changes for about five clocks, then shows the result
 *   laps        normally distributed, with mean_laps and sigma_laps
 *   timeout     the ring runs on if the count would be above max_laps
 *   winner      as set by the test
 *
 * racer_model.v is the realistic one. Not synthesisable.
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module racer (
    // Race control, levels
    input  wire        start,   // 0 = cleared, 1 = race
    input  wire        clr,     // 1 clears the lap counter

    // Trim, a level: half A in [14:0]. Changes only while start is 0
    input  wire [29:0] sel,

    // Result, not synchronous to any clock. Valid once the ring has stopped
    output wire [13:0] laps,
    output wire        winner,
    output wire        mon      // Lap clock / 256
);

// Set by the test
integer mean_laps;
integer sigma_laps;     // 0 gives the same count every time
integer max_laps;
integer win;
integer seed;

reg         running;    // For the tests
reg [13:0]  count;
integer     i;
integer     draw;
integer     races;      // Counts them, so that a race sees its own end
integer     id;

initial begin
    seed    = 1;
    max_laps = 16383;
    running = 1'b0;
    count   = 14'd0;
    races   = 0;
end

// No `disable` for a stopped race: Verilator would stop those of all racers
always begin
    wait (start);
    id      = races;
    running = 1'b1;
    for (i = 0; i < 14 && races == id; i = i + 1) #7 if (races == id) count = count + 14'd3;
    draw = mean_laps;
    if (sigma_laps > 0) draw = $dist_normal(seed, mean_laps, sigma_laps);
    while (draw > max_laps && races == id) #7 if (races == id) count = count + 14'd3;
    #7 if (races == id) begin
        count   = draw < 1 ? 1 : draw;
        running = 1'b0;
    end
    wait (races != id);
end

always @(negedge start) begin
    races   = races + 1;
    running = 1'b0;
end

always @(posedge clr) count = 14'd0;

assign laps     = count;
assign winner   = win[0];
assign mon      = count[7];

endmodule

`resetall
