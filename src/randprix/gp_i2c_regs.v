/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*!
 * @title Registers
 * Register map of the TRNG, between the byte streams of [i2c_slave] and the
 * other blocks.
 *
 *   written   the first byte of a transfer is the pointer, the rest are data
 *   read      the register at the pointer, always ready
 *   pointer   goes up after each data byte, but stays at DATA and at 0x1F
 *
 *   settings  leave as levels, flags and results come in as levels
 *   commands  a trim waits until it is taken, a calibration is always taken
 *   IRQ       a bit is set when a flag changes. That wins over a clear in the
 *             same clock, so no event is lost
 *
 * No byte is taken while a trim command waits.
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module gp_i2c_regs #(
    parameter N_RACERS   = 3,           //! 1 to 4
    parameter MIN_USABLE = 3'd1,        //! Only shown in CONFIG
    parameter TMAX_RESET = 8'd200       //! After reset and LOCK, 4 clocks each
)(
    input  wire                          clk,
    input  wire                          rst_n,

    //! Transfer in progress, a level from [i2c_slave]
    input  wire                          active,

    //! Written bytes AXIS input
    input  wire        [            7:0] s_wr_axis_tdata,
    input  wire                          s_wr_axis_tvalid,
    output wire                          s_wr_axis_tready,

    //! Random byte AXIS input
    input  wire        [            7:0] s_rand_axis_tdata,
    input  wire                          s_rand_axis_tvalid,
    output wire                          s_rand_axis_tready,

    //! Flags, levels, one bit per racer
    input  wire        [   N_RACERS-1:0] usable,
    input  wire        [   N_RACERS-1:0] health_fail,
    input  wire        [   N_RACERS-1:0] tune_fail,
    input  wire        [   N_RACERS-1:0] spread_warning,
    input  wire        [   N_RACERS-1:0] spread_fail,
    input  wire        [   N_RACERS-1:0] cal_pending,       //! Not finished yet

    //! Flags, levels
    input  wire                          alarm,

    //! Only to be read, levels
    input  wire        [            4:0] level,             //! Bytes that wait
    input  wire        [            7:0] lap_time,          //! Of racer_sel

    //! Trim codes in use, levels, one per racer
    input  wire        [ N_RACERS*4-1:0] trim_coarse,
    input  wire        [ N_RACERS*4-1:0] trim_medium,
    input  wire        [N_RACERS*16-1:0] trim_choice,

    //! Bytes to send AXIS output. Always the present value of the register
    output wire        [            7:0] m_rd_axis_tdata,
    output wire                          m_rd_axis_tvalid,
    input  wire                          m_rd_axis_tready,

    //! Settings, levels that may change at any time
    output wire        [            1:0] mode,              //! As in CTRL
    output wire        [            1:0] racer_sel,         //! CTRL.SEL
    output wire                          auto_cal,
    output wire                          trim_dir,
    output wire        [   N_RACERS-1:0] enable,
    output wire        [            7:0] tmax,
    output wire        [            1:0] min_laps,
    output wire        [   N_RACERS-1:0] manual,
    output wire                          lock,

    //! IRQ pin, open drain: 1 pulls it low
    output wire                          irq_low,

    //! New trim code output, with one valid and ready per racer
    output wire signed [            3:0] m_trim_coarse,
    output wire signed [            3:0] m_trim_medium,
    output wire        [           15:0] m_trim_choice,
    output wire        [   N_RACERS-1:0] m_trim_valid,
    input  wire        [   N_RACERS-1:0] m_trim_ready,

    //! Calibration request output. Always taken, so no ready
    output wire        [   N_RACERS-1:0] m_cal_racers,
    output wire                          m_cal_full,        //! 0 = quick search
    output wire                          m_cal_valid
);

localparam [4:0] REG_CTRL     = 5'h00;
localparam [4:0] REG_STATUS   = 5'h01;
localparam [4:0] REG_DATA     = 5'h02;
localparam [4:0] REG_CAL      = 5'h03;
localparam [4:0] REG_ENABLE   = 5'h04;
localparam [4:0] REG_FAIL     = 5'h0A;
localparam [4:0] REG_TMAX     = 5'h0B;
localparam [4:0] REG_MINLAPS  = 5'h0D;
localparam [4:0] REG_ID       = 5'h0F;
localparam [4:0] REG_STEP     = 5'h10;
localparam [4:0] REG_CHOICE_A = 5'h11;      // Half A of the ring
localparam [4:0] REG_CHOICE_B = 5'h12;
localparam [4:0] REG_MANUAL   = 5'h13;
localparam [4:0] REG_LOCK     = 5'h17;
localparam [4:0] REG_CONFIG   = 5'h18;
localparam [4:0] REG_SPREAD   = 5'h19;
localparam [4:0] REG_IRQ      = 5'h1A;
localparam [4:0] REG_IRQ_EN   = 5'h1B;
localparam [4:0] REG_LEVEL    = 5'h1C;
localparam [4:0] REG_LAPTIME  = 5'h1D;
localparam [4:0] REG_END      = 5'h1F;      // Nothing here, and above it

// Fields of CONFIG
localparam [2:0] RACERS = N_RACERS;
localparam [2:0] USABLE = MIN_USABLE;

reg [4:0]   ptr_reg;
reg         first_reg;      //! The next written byte is the pointer
reg         active_last_reg;
reg         underflow_reg;

reg [         1:0]  mode_reg;
reg [         1:0]  sel_reg;
reg                 auto_reg;
reg                 dir_reg;
reg [N_RACERS-1:0]  enable_reg;
reg [         7:0]  tmax_reg;
reg [         1:0]  min_laps_reg;
reg [N_RACERS-1:0]  manual_reg;
reg                 lock_reg;
reg [         3:0]  irq_reg;
reg [         3:0]  irq_en_reg;

reg [N_RACERS-1:0]  trim_valid_reg;     //! Racer whose trim command waits
reg [         1:0]  trim_part_reg;      //! Which of the three registers it is
reg [         7:0]  trim_byte_reg;
reg [N_RACERS-1:0]  cal_racers_reg;
reg                 cal_full_reg;
reg                 cal_valid_reg;

reg [N_RACERS-1:0]  health_last_reg;    //! Flags one clock ago, to see events
reg [N_RACERS-1:0]  tune_last_reg;
reg [N_RACERS-1:0]  warning_last_reg;
reg [N_RACERS-1:0]  spread_last_reg;
reg [N_RACERS-1:0]  cal_last_reg;
reg                 alarm_last_reg;

wire        write     = s_wr_axis_tvalid && s_wr_axis_tready;
wire        read      = m_rd_axis_tready;
wire [7:0]  data      = s_wr_axis_tdata;
wire        ptr_stays = ptr_reg == REG_DATA || ptr_reg == REG_END;

/* ****************************************************************************
 * The selected racer, and the flags in fields of four bits, one per racer
 * ************************************************************************* */
reg [N_RACERS-1:0]  sel_hot;    //! 0 if the selected racer is not built
reg [         3:0]  now_coarse;
reg [         3:0]  now_medium;
reg [        15:0]  now_choice;
reg [         3:0]  usable_4;
reg [         3:0]  health_4;
reg [         3:0]  tune_4;
reg [         3:0]  warning_4;
reg [         3:0]  spread_4;
reg [         3:0]  cal_4;
reg [         3:0]  enable_4;
integer i;

always @* begin
    sel_hot    = {N_RACERS{1'b0}};
    now_coarse = 4'd0;
    now_medium = 4'd0;
    now_choice = 16'd0;
    usable_4   = 4'd0;
    health_4   = 4'd0;
    tune_4     = 4'd0;
    warning_4  = 4'd0;
    spread_4   = 4'd0;
    cal_4      = 4'd0;
    enable_4   = 4'd0;

    for (i = 0; i < N_RACERS; i = i + 1) begin
        usable_4[i]  = usable[i];
        health_4[i]  = health_fail[i];
        tune_4[i]    = tune_fail[i];
        warning_4[i] = spread_warning[i];
        spread_4[i]  = spread_fail[i];
        cal_4[i]     = cal_pending[i];
        enable_4[i]  = enable_reg[i];
        if (sel_reg == i[1:0]) begin
            sel_hot[i] = 1'b1;
            now_coarse = trim_coarse[i*4 +: 4];
            now_medium = trim_medium[i*4 +: 4];
            now_choice = trim_choice[i*16 +: 16];
        end
    end
end

wire is_manual = |(manual_reg & sel_hot);
wire any_flag  = |{health_fail, tune_fail, spread_warning, spread_fail};

/* ****************************************************************************
 * Trim command: the written register, and the other two as they are in use.
 * The racer select cannot change while it waits
 * ************************************************************************* */
wire signed [3:0] new_coarse = data[3:0];
wire signed [3:0] new_medium = data[7:4];

wire [3:0] lim_coarse = new_coarse > 4'sd4  ? 4'd4 :
                        new_coarse < -4'sd4 ? 4'd12 : data[3:0];
wire [3:0] lim_medium = new_medium > 4'sd3  ? 4'd3 :
                        new_medium < -4'sd3 ? 4'd13 : data[7:4];

wire step_waits = trim_part_reg == 2'd0;

assign m_trim_coarse    = step_waits ? trim_byte_reg[3:0] : now_coarse;
assign m_trim_medium    = step_waits ? trim_byte_reg[7:4] : now_medium;

assign m_trim_choice[7:0]  = trim_part_reg == 2'd1 ? trim_byte_reg
                                                   : now_choice[7:0];
assign m_trim_choice[15:8] = trim_part_reg == 2'd2 ? trim_byte_reg
                                                   : now_choice[15:8];

/* ****************************************************************************
 * Read
 * ************************************************************************* */
reg [7:0] value;

always @* begin
    case (ptr_reg)
        REG_CTRL:    value = {1'b0, dir_reg, 1'b0, auto_reg,
                              sel_reg, mode_reg};
        REG_STATUS:  value = {usable_4, underflow_reg, alarm, any_flag,
                              s_rand_axis_tvalid};
        REG_DATA:     value = s_rand_axis_tvalid ? s_rand_axis_tdata : 8'd0;
        REG_CAL:      value = {4'd0, cal_4};
        REG_ENABLE:   value = {4'd0, enable_4};
        REG_FAIL:     value = {tune_4, health_4};
        REG_TMAX:     value = tmax_reg;
        REG_MINLAPS:  value = {6'd0, min_laps_reg};
        REG_ID:       value = 8'hE7;
        REG_STEP:     value = {now_medium, now_coarse};
        REG_CHOICE_A: value = now_choice[7:0];
        REG_CHOICE_B: value = now_choice[15:8];
        REG_MANUAL:   value = {7'd0, is_manual};
        REG_LOCK:     value = {7'd0, lock_reg};
        REG_CONFIG:   value = {2'd0, USABLE, RACERS};
        REG_SPREAD:   value = {spread_4, warning_4};
        REG_IRQ:      value = {4'd0, irq_reg};
        REG_IRQ_EN:   value = {4'd0, irq_en_reg};
        REG_LEVEL:    value = {3'd0, level};
        REG_LAPTIME:  value = lap_time;
        default:      value = 8'd0;
    endcase
end

assign m_rd_axis_tdata      = value;
assign m_rd_axis_tvalid     = 1'b1;
assign s_rand_axis_tready   = read && ptr_reg == REG_DATA;

/* ****************************************************************************
 * Interrupt events. A calibration that fails again has its flag set already,
 * so its end counts too.
 * ************************************************************************* */
wire [N_RACERS-1:0] cal_end = cal_last_reg & ~cal_pending;

wire [3:0] event_bits = {
    |cal_last_reg && !(|cal_pending),
    alarm && !alarm_last_reg,
    |(spread_warning & ~warning_last_reg),
    |{health_fail & ~health_last_reg, tune_fail & ~tune_last_reg,
      spread_fail & ~spread_last_reg, cal_end & tune_fail}
};

wire [3:0] irq_clear = (write && !first_reg && ptr_reg == REG_IRQ)
                       ? data[3:0] : 4'd0;

always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
        ptr_reg          <= REG_CTRL;
        first_reg        <= 1'b1;
        active_last_reg  <= 1'b0;
        underflow_reg    <= 1'b0;
        mode_reg         <= 2'd0;
        sel_reg          <= 2'd0;
        auto_reg         <= 1'b0;
        dir_reg          <= 1'b0;
        enable_reg       <= {N_RACERS{1'b1}};
        tmax_reg         <= TMAX_RESET;
        min_laps_reg     <= 2'd0;
        manual_reg       <= {N_RACERS{1'b0}};
        lock_reg         <= 1'b0;
        irq_reg          <= 4'd0;
        irq_en_reg       <= 4'b0101;
        trim_valid_reg   <= {N_RACERS{1'b0}};
        trim_part_reg    <= 2'd0;
        trim_byte_reg    <= 8'd0;
        cal_racers_reg   <= {N_RACERS{1'b0}};
        cal_full_reg     <= 1'b0;
        cal_valid_reg    <= 1'b0;
        health_last_reg  <= {N_RACERS{1'b0}};
        tune_last_reg    <= {N_RACERS{1'b0}};
        warning_last_reg <= {N_RACERS{1'b0}};
        spread_last_reg  <= {N_RACERS{1'b0}};
        cal_last_reg     <= {N_RACERS{1'b0}};
        alarm_last_reg   <= 1'b1;       // An alarm from the start is no event
    end else begin
        health_last_reg  <= health_fail;
        tune_last_reg    <= tune_fail;
        warning_last_reg <= spread_warning;
        spread_last_reg  <= spread_fail;
        cal_last_reg     <= cal_pending;
        alarm_last_reg   <= alarm;
        irq_reg          <= (irq_reg & ~irq_clear) | event_bits;

        trim_valid_reg <= trim_valid_reg & ~m_trim_ready;
        cal_valid_reg  <= 1'b0;

        // Not at the end of a transfer: its last byte may still be waiting
        active_last_reg <= active;
        if (active && !active_last_reg) first_reg <= 1'b1;

        if (read) begin
            if (!ptr_stays) ptr_reg <= ptr_reg + 5'd1;
            if (ptr_reg == REG_STATUS) underflow_reg <= 1'b0;
            if (ptr_reg == REG_DATA && !s_rand_axis_tvalid) begin
                underflow_reg <= 1'b1;
            end
        end

        if (write && first_reg) begin
            first_reg <= 1'b0;
            ptr_reg   <= (|data[7:5]) ? REG_END : data[4:0];
        end else if (write) begin
            if (!ptr_stays) ptr_reg <= ptr_reg + 5'd1;

            // These work with and without LOCK
            case (ptr_reg)
                REG_CTRL: begin
                    if (!data[1] || !lock_reg) mode_reg <= data[1:0];
                    sel_reg <= data[3:2];
                end
                REG_CAL: begin
                    cal_racers_reg <= data[N_RACERS-1:0];
                    cal_full_reg   <= data[4];
                    cal_valid_reg  <= |data[N_RACERS-1:0];
                end
                REG_IRQ_EN: irq_en_reg <= data[3:0];
                default: ;
            endcase

            if (!lock_reg) begin
                case (ptr_reg)
                    REG_CTRL: begin
                        auto_reg <= data[4];
                        dir_reg  <= data[6];
                    end
                    REG_ENABLE:  enable_reg   <= data[N_RACERS-1:0];
                    REG_TMAX:    tmax_reg     <= data;
                    REG_MINLAPS: min_laps_reg <= data[1:0];
                    REG_STEP, REG_CHOICE_A, REG_CHOICE_B: begin
                        trim_valid_reg <= manual_reg & sel_hot;
                        trim_part_reg  <= ptr_reg[1:0];
                        trim_byte_reg  <= ptr_reg == REG_STEP
                                          ? {lim_medium, lim_coarse} : data;
                    end
                    REG_MANUAL: begin
                        manual_reg <= data[0] ? manual_reg | sel_hot
                                              : manual_reg & ~sel_hot;
                    end
                    REG_LOCK: begin
                        if (data[0]) begin
                            lock_reg       <= 1'b1;
                            mode_reg       <= 2'd0;
                            auto_reg       <= 1'b1;
                            enable_reg     <= {N_RACERS{1'b1}};
                            tmax_reg       <= TMAX_RESET;
                            manual_reg     <= {N_RACERS{1'b0}};
                            cal_racers_reg <= {N_RACERS{1'b1}};
                            cal_full_reg   <= 1'b1;
                            cal_valid_reg  <= 1'b1;
                        end
                    end
                    default: ;
                endcase
            end
        end
    end
end

assign mode         = mode_reg;
assign racer_sel    = sel_reg;
assign auto_cal     = auto_reg;
assign trim_dir     = dir_reg;
assign enable       = enable_reg;
assign tmax         = tmax_reg;
assign min_laps     = min_laps_reg;
assign manual       = manual_reg;
assign lock         = lock_reg;
assign irq_low      = |(irq_reg & irq_en_reg);

assign m_cal_racers = cal_racers_reg;
assign m_cal_full   = cal_full_reg;
assign m_cal_valid  = cal_valid_reg;
assign m_trim_valid = trim_valid_reg;

assign s_wr_axis_tready = !(|trim_valid_reg);

endmodule

`resetall
