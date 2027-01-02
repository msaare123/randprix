/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * The iCE40 cells of macro/racer_ice40/racer.v, for simulation.
 *
 * Every LUT input has its own delay, for rising and for falling edges: local
 * wire, input mux and LUT. They are the typical iCE40UP values that Project
 * IceStorm publishes in icefuzz/timings_up5k.txt. Real chips differ and have
 * noise, which is not in here.
 */

// Language: SystemVerilog, for fork and join_none

`resetall
`timescale 1ns / 1ps
`default_nettype none

module ice40_pin #(
    parameter RISE_PS = 0,
    parameter FALL_PS = 0
)(
    input  wire d,
    output reg  q
);

integer edges = 0;
integer shown = 0;

// When a falling edge overtakes the rising one before it, the pulse is gone
always @(d) begin
    edges = edges + 1;
    fork
        automatic integer id = edges;
        automatic reg value = d;
        begin
            #((value ? RISE_PS : FALL_PS) / 1000.0);
            if (id > shown) begin
                shown = id;
                q = value;
            end
        end
    join_none
end

endmodule

module SB_LUT4 #(
    parameter [15:0] LUT_INIT = 16'd0
)(
    output wire O,
    input  wire I0,
    input  wire I1,
    input  wire I2,
    input  wire I3
);

wire [3:0] pin;

ice40_pin #(.RISE_PS(1951), .FALL_PS(1659)) pin_0_inst (.d(I0), .q(pin[0]));
ice40_pin #(.RISE_PS(1908), .FALL_PS(1625)) pin_1_inst (.d(I1), .q(pin[1]));
ice40_pin #(.RISE_PS(1908), .FALL_PS(1608)) pin_2_inst (.d(I2), .q(pin[2]));
ice40_pin #(.RISE_PS(1702), .FALL_PS(1393)) pin_3_inst (.d(I3), .q(pin[3]));

assign O = LUT_INIT[pin];

endmodule

module SB_DFFR (output reg Q, input wire C, input wire D, input wire R);
always @(posedge C or posedge R) Q <= !R && D;
endmodule

module SB_DFFNR (output reg Q, input wire C, input wire D, input wire R);
always @(negedge C or posedge R) Q <= !R && D;
endmodule

module SB_GB (output wire GLOBAL_BUFFER_OUTPUT, input wire USER_SIGNAL_TO_GLOBAL_BUFFER);
assign GLOBAL_BUFFER_OUTPUT = USER_SIGNAL_TO_GLOBAL_BUFFER;
endmodule

`resetall
