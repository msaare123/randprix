/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*!
 * @title Clock gate
 * Clock gate: the one place where a gated clock is made.
 *
 *   en     in one clock, taken while clk is low
 *   gclk   is high in the first half of the next clock, without glitches
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module clock_gate (
    input  wire clk,

    //! A level, may change after every rising edge
    input  wire en,

    //! Gated clock
    output wire gclk
);

`ifdef SYNTHESIS

(* keep *) sg13cmos5l_lgcp_1 gate_inst (
    // Clock
    .CLK    (clk),

    // Enable
    .GATE   (en),

    // Gated clock
    .GCLK   (gclk)
);

`else

reg en_held;    //! Holds still while clk is high

/* verilator lint_off LATCH */  // The library cell holds this latch as well
always @* begin
    if (!clk) en_held = en;
end
/* verilator lint_on LATCH */

assign gclk = clk && en_held;

`endif

endmodule

`resetall
