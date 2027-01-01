/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*!
 * @title Random byte
 * Holds the 8 newest random bits for I2C. No bit is ever read twice.
 *
 *   bits    always flow: a new one pushes out the oldest, read or not
 *   count   bits since the last read. At 8 the byte may be read
 *   read    takes the whole byte, and the count starts again
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module gp_shift_reg (
    input  wire       clk,
    input  wire       rst_n,

    //! Control, a level
    input  wire       clear,            //! 1 holds the count at 0

    //! Random bits AXIS input, 1 bit per beat. Always taken, so no tready
    input  wire       s_axis_tdata,
    input  wire       s_axis_tvalid,

    //! Random byte AXIS output, oldest bit on top. It follows the newest
    //! bits until it is taken, and is withdrawn by clear
    output wire [7:0] m_axis_tdata,
    output wire       m_axis_tvalid,    //! Also the data valid flag
    input  wire       m_axis_tready
);

reg [7:0]   data_reg;
reg [3:0]   count_reg;      //! Bits since the last read. Stops at 8: bit 3

wire take = m_axis_tvalid && m_axis_tready;

always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
        data_reg  <= 8'd0;
        count_reg <= 4'd0;
    end else begin
        if (s_axis_tvalid) data_reg <= {data_reg[6:0], s_axis_tdata};

        // A bit that arrives during a read is the first of the next byte
        if (clear) begin
            count_reg <= 4'd0;
        end else if (take) begin
            count_reg <= {3'd0, s_axis_tvalid};
        end else if (s_axis_tvalid && !count_reg[3]) begin
            count_reg <= count_reg + 4'd1;
        end
    end
end

assign m_axis_tdata     = data_reg;
assign m_axis_tvalid    = count_reg[3] && !clear;

endmodule

`resetall
