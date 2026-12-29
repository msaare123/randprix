/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * Racer: the edge-racing ring with its lap counter.
 *
 *   start     both start NANDs launch an edge, half a ring apart
 *   race      the edges run round the ring until one catches the other
 *   laps      counts the rising edges of ak, one per lap
 *   winner    inverse of the final level of ak
 *
 *   half A -- ak --> half B -- bk --> half A
 *             |                |
 *   counter, winner inverter   dummy flip-flop, dummy inverter
 *
 * The dummies make the load on bk equal to the load on ak. Without them the
 * ring is out of balance, so they must stay although nothing reads them.
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module racer (
    // Race control, levels
    input  wire        start,       // 0 = cleared, 1 = race
    input  wire        clr,         // 1 clears the lap counter

    // Trim, a level: half A in [14:0]. Changes only while start is 0
    input  wire [29:0] sel,

    // Result, not synchronous to any clock. Valid once the ring has stopped
    output wire [13:0] laps,
    output wire        winner,
    output wire        mon          // Lap clock / 256
);

/* verilator lint_off UNOPTFLAT */  // The ring is a loop on purpose
wire ak;
wire bk;
/* verilator lint_on UNOPTFLAT */

racer_half
half_a_inst (
    // Race control
    .start  (start),

    // Ring
    .in     (bk),
    .out    (ak),

    // Trim
    .sel    (sel[14:0])
);

racer_half
half_b_inst (
    // Race control
    .start  (start),

    // Ring
    .in     (ak),
    .out    (bk),

    // Trim
    .sel    (sel[29:15])
);

wire clr_n;

(* keep *)
sg13cmos5l_inv_4
clr_inst (
    // Reset of all counter flip-flops
    .Y  (clr_n),
    .A  (clr)
);

wire [13:0] laps_n;
wire [14:0] lap_clk = {laps_n, ak};

(* keep *)
sg13cmos5l_buf_1
mon_inst (
    // Keeps the long debug wire off the counter
    .X  (mon),
    .A  (laps[7])
);

genvar i;

generate
for (i = 0; i < 14; i = i + 1) begin : g_count
    (* keep *)
    sg13cmos5l_dfrbpq_1
    bit_inst (
        // Toggles on every rising edge of its clock
        .Q          (laps[i]),
        .CLK        (lap_clk[i]),
        .D          (laps_n[i]),
        .RESET_B    (clr_n)
    );

    (* keep *)
    sg13cmos5l_inv_1
    inv_inst (
        // Next value, and the clock of the next bit
        .Y  (laps_n[i]),
        .A  (laps[i])
    );
end
endgenerate

wire dummy;
wire dummy_n;

(* keep *)
sg13cmos5l_dfrbpq_1
dummy_bit_inst (
    // Same load on bk as counter bit 0 on ak, toggling the same way
    .Q          (dummy),
    .CLK        (bk),
    .D          (dummy_n),
    .RESET_B    (clr_n)
);

(* keep *)
sg13cmos5l_inv_1
dummy_inv_inst (
    // Next value of the dummy
    .Y  (dummy_n),
    .A  (dummy)
);

(* keep *)
sg13cmos5l_inv_1
winner_inst (
    // Final level of ak
    .Y  (winner),
    .A  (ak)
);

wire winner_dummy;

(* keep *)
sg13cmos5l_inv_1
winner_dummy_inst (
    // Same load on bk as the winner inverter on ak
    .Y  (winner_dummy),
    .A  (bk)
);

// Outputs that nothing reads
wire _unused = &{lap_clk[14], winner_dummy, 1'b0};

endmodule

`resetall
