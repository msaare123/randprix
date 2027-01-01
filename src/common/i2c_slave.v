/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*!
 * @title I2C bus
 * I2C slave: the bus protocol only. It knows nothing about registers.
 *
 * One bus can serve several devices, each with its own address and its own byte
 * streams. The address of a transfer decides which device is connected.
 *
 *   SCL, SDA --> sync_2ff --> glitch filter --> state machine --> SDA low
 *                                                |        ^
 *                              written bytes <---+        +--- bytes to send
 *
 * There is no clock stretching, so the host never waits:
 *   written   if a byte is still not taken when the next one starts, the
 *             next one gets no ACK
 *   sent      without a byte in time, the host reads 0x00
 *
 * SDA is seen two clocks later than SCL. A host may change SDA together with
 * the falling edge of SCL, and that must not look like a START or a STOP. The
 * chip itself changes SDA at least 300 ns after that edge, as I2C asks.
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module i2c_slave #(
    parameter N_DEV     = 1,

    //! Upper five address bits of each device, device 0 lowest. All different
    parameter ADDR_HIGH = 5'b01010
)(
    input  wire               clk,
    input  wire               rst_n,

    //! Lower address bits of all devices, a level. May change only while the
    //! bus is idle
    input  wire [        1:0] addr_low,

    //! Bus pins, not synchronous to clk
    input  wire               scl,
    input  wire               sda,

    //! Bytes to send AXIS inputs, one per device, 1 byte per beat. Taken after
    //! each ACK
    input  wire [N_DEV*8-1:0] s_axis_tdata,
    input  wire [  N_DEV-1:0] s_axis_tvalid,
    output wire [  N_DEV-1:0] s_axis_tready,

    //! SDA, open drain: 1 pulls it low
    output wire               sda_low,

    //! One level per device: 1 from its address to the end of the transfer. It
    //! is 0 before every address, also after a repeated START
    output wire [  N_DEV-1:0] active,

    //! Written bytes AXIS outputs, one per device, 1 byte per beat
    output wire [N_DEV*8-1:0] m_axis_tdata,
    output wire [  N_DEV-1:0] m_axis_tvalid,
    input  wire [  N_DEV-1:0] m_axis_tready
);

/*! ***************************************************************************
 * sync_2ff: SCL and SDA to clk. An idle bus is 1
 * ************************************************************************* */
wire scl_sync;
wire sda_sync;

//! @title SCL synchroniser
sync_2ff #(
    .RESET_VALUE    (1'b1)
) sync_scl_inst (
    .clk            (clk),
    .rst_n          (rst_n),

    // Pin
    .d              (scl),

    // To the filter
    .q              (scl_sync)
);

//! @title SDA synchroniser
sync_2ff #(
    .RESET_VALUE    (1'b1)
) sync_sda_inst (
    .clk            (clk),
    .rst_n          (rst_n),

    // Pin
    .d              (sda),

    // To the filter
    .q              (sda_sync)
);

localparam [2:0] STATE_IDLE     = 3'd0;     // Not addressed, waits for START
localparam [2:0] STATE_ADDR     = 3'd1;     // Address and direction come in
localparam [2:0] STATE_WRITE    = 3'd2;     // A byte comes in
localparam [2:0] STATE_ACK      = 3'd3;     // Our ACK is on the bus
localparam [2:0] STATE_LOAD     = 3'd4;     // ACK seen, the next byte is due
localparam [2:0] STATE_READ     = 3'd5;     // A byte goes out
localparam [2:0] STATE_HOST_ACK = 3'd6;     // The host answers

reg [2:0]   scl_old_reg;        //! Last three samples
reg [2:0]   sda_old_reg;
reg         scl_reg;            //! After the filter
reg         sda_reg;
reg         scl_last_reg;
reg [3:0]   hold_reg;           //! Clocks since SCL fell, stops at 15
reg [2:0]   sda_late_reg;       //! Two clocks later, and one more to see edges

reg [      2:0] state_reg;
reg [      3:0] cnt_reg;        //! Bits of this byte, 0 to 8
reg [      7:0] shift_reg;      //! Byte coming in or going out
reg             read_reg;       //! Direction bit: 1 = the host reads
reg             load_reg;       //! Next byte to send is still missing
reg             valid_reg;
reg             low_reg;
reg             active_reg;
reg [N_DEV-1:0] dev_reg;        //! Device of this transfer, one-hot

// A level counts after 80 ns, so spikes up to 50 ns are ignored
wire scl_high = &{scl_old_reg, scl_sync};
wire scl_low  = ~|{scl_old_reg, scl_sync};
wire sda_high = &{sda_old_reg, sda_sync};
wire sda_zero = ~|{sda_old_reg, sda_sync};

wire scl_rise = scl_reg && !scl_last_reg;
wire scl_fall = hold_reg == 4'd10;      //! After the hold time
wire sda_bit  = sda_late_reg[1];
wire start    = scl_reg && scl_last_reg && sda_late_reg[2] && !sda_bit;
wire stop     = scl_reg && scl_last_reg && !sda_late_reg[2] && sda_bit;
wire byte_end = cnt_reg == 4'd8;

wire [N_DEV-1:0] match;     //! The address that has come in

genvar d;

generate
for (d = 0; d < N_DEV; d = d + 1) begin : g_dev
    assign match[d] = shift_reg[7:1] == {ADDR_HIGH[d*5 +: 5], addr_low};
end
endgenerate

reg [7:0] send_data;    //! From the device of this transfer
integer i;

always @* begin
    send_data = 8'd0;
    for (i = 0; i < N_DEV; i = i + 1) begin
        if (dev_reg[i]) send_data = send_data | s_axis_tdata[i*8 +: 8];
    end
end

always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
        scl_old_reg  <= 3'b111;
        sda_old_reg  <= 3'b111;
        scl_reg      <= 1'b1;
        sda_reg      <= 1'b1;
        scl_last_reg <= 1'b1;
        hold_reg     <= 4'd15;
        sda_late_reg <= 3'b111;
        state_reg    <= STATE_IDLE;
        cnt_reg      <= 4'd0;
        shift_reg    <= 8'd0;
        read_reg     <= 1'b0;
        load_reg     <= 1'b0;
        valid_reg    <= 1'b0;
        low_reg      <= 1'b0;
        active_reg   <= 1'b0;
        dev_reg      <= {N_DEV{1'b0}};
    end else begin
        scl_old_reg  <= {scl_old_reg[1:0], scl_sync};
        sda_old_reg  <= {sda_old_reg[1:0], sda_sync};
        scl_reg      <= (scl_reg || scl_high) && !scl_low;
        sda_reg      <= (sda_reg || sda_high) && !sda_zero;
        scl_last_reg <= scl_reg;
        if (scl_reg) hold_reg <= 4'd0;
        else if (hold_reg != 4'd15) hold_reg <= hold_reg + 4'd1;
        sda_late_reg <= {sda_late_reg[1:0], sda_reg};

        if (|(m_axis_tvalid & m_axis_tready)) valid_reg <= 1'b0;

        if (|(s_axis_tvalid & s_axis_tready)) begin
            shift_reg <= send_data;
            load_reg  <= 1'b0;
        end

        case (state_reg)
            STATE_ADDR: begin
                if (scl_rise) begin
                    shift_reg <= {shift_reg[6:0], sda_bit};
                    cnt_reg <= cnt_reg + 4'd1;
                end
                if (scl_fall && byte_end) begin
                    read_reg <= shift_reg[0];
                    if (|match) begin
                        dev_reg    <= match;
                        state_reg  <= STATE_ACK;
                        low_reg    <= 1'b1;
                        active_reg <= 1'b1;
                    end else begin
                        state_reg <= STATE_IDLE;
                    end
                end
            end
            STATE_WRITE: begin
                if (scl_rise) begin
                    if (valid_reg) begin
                        state_reg  <= STATE_IDLE;
                        active_reg <= 1'b0;
                    end else begin
                        shift_reg <= {shift_reg[6:0], sda_bit};
                        cnt_reg <= cnt_reg + 4'd1;
                    end
                end
                // Not at the rising edge: that can belong to a STOP
                if (scl_fall && byte_end) begin
                    state_reg <= STATE_ACK;
                    low_reg   <= 1'b1;
                    valid_reg <= 1'b1;
                end
            end
            STATE_ACK: begin
                cnt_reg <= 4'd0;
                if (scl_rise && read_reg) begin
                    state_reg <= STATE_LOAD;
                    shift_reg <= 8'd0;
                    load_reg  <= 1'b1;
                end
                if (scl_fall) begin
                    state_reg <= STATE_WRITE;
                    low_reg   <= 1'b0;
                end
            end
            STATE_LOAD, STATE_READ: begin
                if (scl_fall) begin
                    load_reg <= 1'b0;
                    if (byte_end) begin
                        state_reg <= STATE_HOST_ACK;
                        low_reg   <= 1'b0;
                    end else begin
                        state_reg <= STATE_READ;
                        low_reg   <= !shift_reg[7];
                        shift_reg <= {shift_reg[6:0], 1'b0};
                        cnt_reg <= cnt_reg + 4'd1;
                    end
                end
            end
            STATE_HOST_ACK: begin
                cnt_reg <= 4'd0;
                if (scl_rise) begin
                    if (sda_bit) begin
                        state_reg  <= STATE_IDLE;
                        active_reg <= 1'b0;
                    end else begin      // shift_reg is 0: all bits are out
                        state_reg <= STATE_LOAD;
                        load_reg  <= 1'b1;
                    end
                end
            end
            default: low_reg <= 1'b0;   // STATE_IDLE
        endcase

        // A byte that is still waiting must not change, so the transfer after
        // it is ignored
        if (start || stop) begin
            state_reg  <= (start && !valid_reg) ? STATE_ADDR : STATE_IDLE;
            cnt_reg    <= 4'd0;
            load_reg   <= 1'b0;
            low_reg    <= 1'b0;
            active_reg <= 1'b0;
        end
    end
end

assign s_axis_tready    = dev_reg & {N_DEV{load_reg && !scl_fall}};
assign sda_low          = low_reg;
assign active           = dev_reg & {N_DEV{active_reg}};
assign m_axis_tdata     = {N_DEV{shift_reg}};
assign m_axis_tvalid    = dev_reg & {N_DEV{valid_reg}};

endmodule

`resetall
