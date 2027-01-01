/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*!
 * @title Raw sampler
 * Sends samples without gaps to the shift register, for RAW and LAP mode.
 *
 *   RAW    laps[1] of every race, and nothing for a timeout
 *   LAP    16 bits for every race: timeout, winner, laps, highest bit first
 *
 * It sends only while no byte waits for I2C. The race result waits as well,
 * and so does the racer, which starts no new race.
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module gp_sampler (
    input  wire        clk,
    input  wire        rst_n,

    //! Control, levels
    input  wire        clear,       //! 1 drops results, restarts the record
    input  wire        sel_lap,     //! 1 = LAP. Change only with clear
    input  wire        hold,        //! 1 while a byte waits for I2C

    //! Race result input, one beat per race
    input  wire [13:0] s_laps,
    input  wire        s_winner,
    input  wire        s_timeout,
    input  wire        s_valid,
    output wire        s_ready,

    //! Random bits AXIS output, 1 bit per beat. The receiver takes every bit
    output wire        m_axis_tdata,
    output wire        m_axis_tvalid
);

reg [3:0] index_reg;    //! Bits of the record already sent

wire [15:0] record = {s_timeout, s_winner, s_laps};
wire        send   = !clear && !hold;

always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
        index_reg <= 4'd0;
    end else begin
        if (clear) begin
            index_reg <= 4'd0;
        end else if (sel_lap && m_axis_tvalid) begin
            index_reg <= index_reg + 4'd1;
        end
    end
end

assign m_axis_tdata     = sel_lap ? record[~index_reg] : s_laps[1];
assign m_axis_tvalid    = send && s_valid && (sel_lap || !s_timeout);

assign s_ready = clear || (send && (!sel_lap || (&index_reg)));

endmodule

`resetall
