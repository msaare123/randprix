/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * Behavioural racer for simulation, with the ports of macro/racer/racer.v.
 *
 *   start = 1   follows the gap between the two edges, lap by lap
 *   laps        ripple counter on ak, whose bits settle one after another
 *   winner      inverse of ak: 1 if the race ended with the gap wide open
 *
 * All values are set by the test, from a model.mock_ring.Racer: see load() in
 * racer_mock.py. A race without them stops the simulation. Not synthesisable.
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

/* verilator tracing_off */     // What changes in every lap makes the waves huge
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

// Per lap, in ps, as in model.mock_ring.Racer
real    offset_ps, coarse_ps, medium_ps, noise_ps, flicker_ps;
real    lap_ps, close_ps, ripple_ps;
real    miss_laps;      // Chance that the last lap is lost
integer miss_bit;       // Value of laps[0] before that lap
integer seed;
integer choice_fs [0:15];     // In fs, because cocotb cannot write real arrays

// For the tests
/* verilator tracing_on */
real    mismatch_ps;    // Of this race, without noise
reg     running;        // The edges are still going round
/* verilator tracing_off */

real    gap, low, step;
reg     ak, lost, ended, wide;
integer i;
integer races;          // Counts them, so that a race sees its own end
integer id;

initial begin
    lap_ps  = 0.0;
    seed    = 1;
    running = 1'b0;
    ak      = 1'b1;
    lost    = 1'b0;
    races   = 0;
end

function integer ones;  // Number of selected stages
    input [3:0] bits;
    ones = 32'd0 + bits[0] + bits[1] + bits[2] + bits[3];
endfunction

// No `disable` for a stopped race: Verilator would stop those of all racers
always begin
    wait (start);
    id = races;
    // At power-up start can be 1 until the reset, before the test has loaded values
    if (!(lap_ps > 0.0) && $realtime >= 1.0) begin
        $display("racer_model: no values loaded, see racer_mock.py");
        $finish;
    end
    mismatch_ps = offset_ps + coarse_ps * (ones(sel[3:0]) - ones(sel[18:15]))
                + medium_ps * (ones({1'b0, sel[21:19]}) - ones({1'b0, sel[6:4]}));
    for (i = 0; i < 8; i = i + 1) begin
        if (sel[7 + i])  mismatch_ps = mismatch_ps + choice_fs[i] / 1000.0;
        if (sel[22 + i]) mismatch_ps = mismatch_ps + choice_fs[8 + i] / 1000.0;
    end

    step    = mismatch_ps + flicker_ps * $dist_normal(seed, 0, 1000000) / 1.0e6;
    gap     = lap_ps / 2;
    running = lap_ps > 0.0;
    #(lap_ps / 2000.0) if (races == id) ak = 1'b0;
    while (running && races == id) begin
        gap   = gap + step + noise_ps * $dist_normal(seed, 0, 1000000) / 1.0e6;
        wide  = gap >= lap_ps - close_ps;
        ended = wide || gap <= close_ps;
        lost  = ended && laps[0] == miss_bit[0]
                && $dist_uniform(seed, 0, 999999) < 1.0e6 * miss_laps;
        low   = gap < 0.0 ? 0.0 : gap > lap_ps ? lap_ps : gap;
        #(low / 1000.0) if (races == id) ak = 1'b1;     // The counted edge
        if ((!ended || wide) && races == id) #((lap_ps - low) / 1000.0) if (races == id) ak = 1'b0;
        if (ended && races == id) running = 1'b0;
    end
    wait (races != id);
end

// Both ends of the ring rest at 1 while start is 0
always @(negedge start) begin
    races   = races + 1;
    running = 1'b0;
    ak      = 1'b1;
    lost    = 1'b0;
end

wire [13:0] count;
reg  [13:0] count_late;

wire [14:0] lap_clk = {~count_late, ak && !lost};

genvar b;

generate
for (b = 0; b < 14; b = b + 1) begin : g_count
    // One register per bit: Verilator does not clear a vector with many clocks
    reg toggle;

    always @(posedge lap_clk[b] or posedge clr) begin
        if (clr) toggle <= 1'b0;
        else     toggle <= !toggle;
    end

    // From power-up on, clr can be 1 without an edge
    initial #0.001 if (clr) toggle <= 1'b0;

    assign count[b] = toggle;
end
endgenerate

always @(count) count_late <= #(ripple_ps / 1000.0) count;

initial #0.001 count_late <= count;

assign laps     = count_late;
assign winner   = !ak;
assign mon      = laps[7];

endmodule
/* verilator tracing_on */

`resetall
