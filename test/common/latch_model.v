/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * Replaces src/common/latch.v in the block tests, and stops the simulation if d
 * changes while the latch is open, or less than a clock of 20 ns before it
 * opens. The timing check of the layout relies on that. Time 0 does not count:
 * the reset is only taking hold then.
 */

`resetall
`timescale 1ns / 1ps
`default_nettype none

module latch (
    input  wire rst_n,
    input  wire gate,
    input  wire d,
    output wire q
);

reg held;
real changed;   // Time of the last change of d

assign q = held;

always @* begin
    if (!rst_n)    held = 1'b0;
    else if (gate) held = d;
end

always @(d) begin
    changed = $realtime;
    if (rst_n && gate && $realtime > 0.0) begin
        $display("%m: d changed while the latch was open");
        $fatal;
    end
end

always @(posedge gate) begin
    if (rst_n && $realtime > 0.0 && $realtime - changed < 20.0) begin
        $display("%m: d changed less than a clock before the latch opened");
        $fatal;
    end
end

endmodule

`resetall
