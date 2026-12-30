/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * One trim stage of the racer: passes in to out over one of two NAND gates.
 *
 *   sel = 0    first path, always a nand2_1
 *   sel = 1    second path, whose cell depends on KIND
 *
 * The select signals must stay on pin B, the lower transistor. On pin A, the
 * stage would remember the previous edge.
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module racer_stage #(
    parameter KIND = "CHOICE"       // "CHOICE", "COARSE" or "MEDIUM"
)(
    // Ring signal
    input  wire in,
    output wire out,

    // Path select, a level. Changes only while the ring is stopped
    input  wire sel
);

wire sel_n;
wire path_0;
wire path_1;

(* keep *)
sg13cmos5l_inv_1
sel_inst (
    // Inverted select
    .Y  (sel_n),
    .A  (sel)
);

(* keep *)
sg13cmos5l_nand2_1
path_0_inst (
    // Path for sel = 0
    .Y  (path_0),
    .A  (in),
    .B  (sel_n)
);

generate
if (KIND == "COARSE") begin : g_coarse
    (* keep *)
    sg13cmos5l_nand3_1
    path_1_inst (
        // Path for sel = 1
        .Y  (path_1),
        .A  (in),
        .B  (sel),
        .C  (sel)
    );
end else if (KIND == "MEDIUM") begin : g_medium
    (* keep *)
    sg13cmos5l_nand2_2
    path_1_inst (
        // Path for sel = 1
        .Y  (path_1),
        .A  (in),
        .B  (sel)
    );
end else begin : g_choice
    (* keep *)
    sg13cmos5l_nand2_1
    path_1_inst (
        // Path for sel = 1
        .Y  (path_1),
        .A  (in),
        .B  (sel)
    );
end
endgenerate

(* keep *)
sg13cmos5l_nand2_1
join_inst (
    // Joins the two paths
    .Y  (out),
    .A  (path_0),
    .B  (path_1)
);

endmodule

`resetall
