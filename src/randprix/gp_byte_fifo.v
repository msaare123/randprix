/*
 * Copyright 2027 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*!
 * @title Output buffer
 * Keeps random bytes in order until I2C reads them.
 *
 *   full     takes a byte only in the clock in which one is read
 *   clear    empties it at once. The bytes can never be read afterwards
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module gp_byte_fifo #(
    parameter ADDR = 4      //! Holds 2^ADDR bytes
)(
    input  wire          clk,
    input  wire          rst_n,

    //! Control, a level
    input  wire          clear,     //! 1 keeps it empty

    //! Random byte AXIS input
    input  wire [   7:0] s_axis_tdata,
    input  wire          s_axis_tvalid,
    output wire          s_axis_tready,

    //! Random byte AXIS output. Withdrawn by clear
    output wire [   7:0] m_axis_tdata,
    output wire          m_axis_tvalid,
    input  wire          m_axis_tready,

    //! Bytes in the buffer, a level
    output wire [ADDR:0] level
);

localparam DEPTH = 1 << ADDR;

reg [DEPTH*8-1:0]   data_reg;
reg [   ADDR-1:0]   wr_reg;     //! Place of the next byte
reg [   ADDR-1:0]   rd_reg;     //! Place of the oldest byte
reg [     ADDR:0]   level_reg;
integer i;

wire push = s_axis_tvalid && s_axis_tready && !clear;
wire pop  = m_axis_tvalid && m_axis_tready;

always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
        data_reg  <= {DEPTH*8{1'b0}};
        wr_reg    <= {ADDR{1'b0}};
        rd_reg    <= {ADDR{1'b0}};
        level_reg <= {ADDR+1{1'b0}};
    end else begin
        for (i = 0; i < DEPTH; i = i + 1) begin
            if (push && wr_reg == i[ADDR-1:0]) begin
                data_reg[i*8 +: 8] <= s_axis_tdata;
            end
        end

        if (clear) begin
            wr_reg    <= {ADDR{1'b0}};
            rd_reg    <= {ADDR{1'b0}};
            level_reg <= {ADDR+1{1'b0}};
        end else begin
            if (push) wr_reg <= wr_reg + 1'b1;
            if (pop)  rd_reg <= rd_reg + 1'b1;
            if (push && !pop) level_reg <= level_reg + 1'b1;
            if (pop && !push) level_reg <= level_reg - 1'b1;
        end
    end
end

assign s_axis_tready    = !level_reg[ADDR] || m_axis_tready;
assign m_axis_tdata     = data_reg[rd_reg*8 +: 8];
assign m_axis_tvalid    = |level_reg && !clear;
assign level            = level_reg;

endmodule

`resetall
