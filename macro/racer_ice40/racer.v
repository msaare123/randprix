/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * Racer for the iCE40UP5K, with the ports of macro/racer/racer.v.
 *
 *   half    a start NAND and 15 trim stages, one LUT each: two logic tiles
 *   stage   the ring signal enters one LUT on a slow and on a faster pin.
 *           Their AND delays only rising edges, their OR only falling ones
 *   trim    sel swaps AND and OR. The two pins set the size of the step:
 *           coarse I0 and I3, medium I0 and I2, choice I0 and I1
 *
 * No stage inverts, so all steps of a kind add up. gp_trim_dec selects coarse
 * and medium stages in opposite halves, so they swap AND and OR the other way
 * round.
 *
 * scripts/build_ice40.py places every cell with an instance name here. Without
 * that the halves do not match.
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
wire [31:0] ring;       // Half A in [15:0]
/* verilator lint_on UNOPTFLAT */

wire ak = ring[15];
wire bk = ring[31];

genvar h;
genvar i;

generate
for (h = 0; h < 2; h = h + 1) begin : g_half
    (* keep *)
    SB_LUT4 #(
        .LUT_INIT   (16'h55FF)      // ~(I0 & I3)
    )
    start_inst (
        // Launches an edge when start rises
        .O  (ring[16 * h]),
        .I0 (start),
        .I1 (1'b0),
        .I2 (1'b0),
        .I3 (ring[31 - 16 * h])
    );

    for (i = 0; i < 15; i = i + 1) begin : g_stage
        wire in = ring[16 * h + i];
        wire s  = sel[15 * h + i];

        if (i < 4) begin : g_coarse
            (* keep *)
            SB_LUT4 #(
                .LUT_INIT   (16'hBB22)      // I1 ? I0 & I3 : I0 | I3
            )
            lut_inst (
                // Coarse stage
                .O  (ring[16 * h + i + 1]),
                .I0 (in),
                .I1 (s),
                .I2 (1'b0),
                .I3 (in)
            );
        end else if (i < 7) begin : g_medium
            (* keep *)
            SB_LUT4 #(
                .LUT_INIT   (16'hFAA0)      // I3 ? I0 | I2 : I0 & I2
            )
            lut_inst (
                // Medium stage
                .O  (ring[16 * h + i + 1]),
                .I0 (in),
                .I1 (1'b0),
                .I2 (in),
                .I3 (s)
            );
        end else begin : g_choice
            (* keep *)
            SB_LUT4 #(
                .LUT_INIT   (16'hEE88)      // I3 ? I0 | I1 : I0 & I1
            )
            lut_inst (
                // Choice stage
                .O  (ring[16 * h + i + 1]),
                .I0 (in),
                .I1 (in),
                .I2 (1'b0),
                .I3 (s)
            );
        end
    end
end
endgenerate

// Only bit 0 runs on the ring, so the narrow last pulse cannot spoil the others
(* keep *)
SB_DFFR
bit_0_inst (
    // Toggles on every lap
    .Q  (laps[0]),
    .C  (ak),
    .D  (!laps[0]),
    .R  (clr)
);

wire lap_2_clk;     // Falls every second lap

SB_GB
clk_inst (
    // Brings the clock to all bits at the same time
    .USER_SIGNAL_TO_GLOBAL_BUFFER   (laps[0]),
    .GLOBAL_BUFFER_OUTPUT           (lap_2_clk)
);

wire [12:0] high_next = laps[13:1] + 13'd1;

generate
for (i = 1; i < 14; i = i + 1) begin : g_count
    SB_DFFNR
    bit_inst (
        // Counts when bit 0 falls
        .Q  (laps[i]),
        .C  (lap_2_clk),
        .D  (high_next[i - 1]),
        .R  (clr)
    );
end
endgenerate

assign mon = laps[7];

wire dummy;

(* keep *)
SB_DFFR
dummy_bit_inst (
    // Same load on bk as counter bit 0 on ak, toggling the same way
    .Q  (dummy),
    .C  (bk),
    .D  (!dummy),
    .R  (clr)
);

(* keep *)
SB_LUT4 #(
    .LUT_INIT   (16'h00FF)      // ~I3
) winner_inst (
    // Final level of ak
    .O          (winner),
    .I0         (1'b0),
    .I1         (1'b0),
    .I2         (1'b0),
    .I3         (ak)
);

wire winner_dummy;

(* keep *)
SB_LUT4 #(
    .LUT_INIT   (16'h00FF)      // ~I3
) winner_dummy_inst (
    // Same load on bk as the winner LUT on ak
    .O          (winner_dummy),
    .I0         (1'b0),
    .I1         (1'b0),
    .I2         (1'b0),
    .I3         (bk)
);

// Output that nothing reads
wire _unused = &{winner_dummy, 1'b0};

endmodule

`resetall
