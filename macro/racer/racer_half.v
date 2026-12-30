/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * One half of the ring: the start NAND, 15 trim stages and 8 inverters.
 *
 *   start = 0    out rests at 1
 *   start = 1    every edge on in reaches out inverted
 *
 * The stages stand in four groups of coarse, medium, choice, choice, inverter,
 * inverter. The last group has no medium stage. Every trim stage then has an
 * even number of inverters before it, so all steps of a kind add up.
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module racer_half (
    // Race control, a level: 0 = cleared, 1 = race
    input  wire        start,

    // Ring signal
    input  wire        in,
    output wire        out,

    // Trim, a level: [3:0] coarse, [6:4] medium, [14:7] choice
    input  wire [14:0] sel
);

/* verilator lint_off UNOPTFLAT */  // The ring is a loop on purpose
wire [4:0] group;
/* verilator lint_on UNOPTFLAT */

(* keep *)
sg13cmos5l_nand2_1
start_inst (
    // Launches an edge when start rises
    .Y  (group[0]),
    .A  (in),
    .B  (start)
);

genvar g;

generate
for (g = 0; g < 4; g = g + 1) begin : g_group
    wire coarse_out;
    wire medium_out;
    wire choice_0;
    wire choice_1;
    wire inv;

    racer_stage #(
        .KIND   ("COARSE")
    )
    coarse_inst (
        // Coarse stage
        .in     (group[g]),
        .out    (coarse_out),
        .sel    (sel[g])
    );

    if (g < 3) begin : g_medium
        racer_stage #(
            .KIND   ("MEDIUM")
        )
        medium_inst (
            // Medium stage
            .in     (coarse_out),
            .out    (medium_out),
            .sel    (sel[4 + g])
        );
    end else begin : g_no_medium
        assign medium_out = coarse_out;
    end

    racer_stage #(
        .KIND   ("CHOICE")
    )
    choice_0_inst (
        // First choice stage
        .in     (medium_out),
        .out    (choice_0),
        .sel    (sel[7 + 2 * g])
    );

    racer_stage #(
        .KIND   ("CHOICE")
    )
    choice_1_inst (
        // Second choice stage
        .in     (choice_0),
        .out    (choice_1),
        .sel    (sel[8 + 2 * g])
    );

    (* keep *)
    sg13cmos5l_inv_1
    inv_0_inst (
        // First inverter
        .Y  (inv),
        .A  (choice_1)
    );

    (* keep *)
    sg13cmos5l_inv_1
    inv_1_inst (
        // Second inverter
        .Y  (group[g + 1]),
        .A  (inv)
    );
end
endgenerate

assign out = group[4];

endmodule

`resetall
