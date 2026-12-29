/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * Names a library cell
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module a7_bad (
    // Data, a level
    input  wire d,
    output wire q
);

/* verilator lint_off MODMISSING */  // The cell library is not loaded
sg13cmos5l_inv_1 cell_inst (
    // Inverter
    .A  (d),
    .Y  ()
);
/* verilator lint_on MODMISSING */

assign q = d;

endmodule

`resetall
