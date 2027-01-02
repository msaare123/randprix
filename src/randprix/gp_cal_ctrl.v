/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*!
 * @title Calibration control
 * Decides which racer is calibrated, and when. One at a time:
 *
 *   IDLE      the next racer is chosen
 *   ASK       its gate closes, and the tuner is asked for a search
 *   SEARCH    the tuner works
 *
 * After a search that has passed, the health gate tests the racer by itself,
 * and the next one can start. Only a racer whose gate is open waits for the end
 * of such tests, so that never two working racers are out at once.
 *
 *   requested     by CAL. The search is a full or a quick one, as asked for
 *   again         was working before an inhibit pause, with AUTO_CAL
 *   failed        a health test or the spread check, with AUTO_CAL. Has a
 *                 limited number of attempts, which a request gives back
 *
 * The first kind goes first. The other two start with a quick search, and go on
 * with a full one if that fails. After its first attempt, a failed racer gets a
 * full one at once. A failed search waits for a request.
 *
 * A disabled racer waits, also in the middle of its calibration, which
 * starts again later. An inhibit pause with AUTO_CAL does the same, and also
 * ends the tests. A racer in manual mode is skipped.
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module gp_cal_ctrl #(
    parameter N_RACERS = 3,         //! 1 to 4
    parameter ATTEMPTS = 2'd3       //! Automatic calibrations per racer
)(
    input  wire                  clk,
    input  wire                  rst_n,

    //! Settings, levels
    input  wire                  auto_cal,
    input  wire                  lock,      //! Its rise starts all again
    input  wire                  inhibit,
    input  wire [  N_RACERS-1:0] enable,
    input  wire [  N_RACERS-1:0] manual,

    //! State of each health gate, a level, racer 0 in the lowest bits
    input  wire [2*N_RACERS-1:0] gate_state,

    //! Calibration request input. Always taken, so no ready
    input  wire [  N_RACERS-1:0] s_racers,
    input  wire                  s_full,    //! 0 = quick search
    input  wire                  s_valid,

    //! Search request output. Withdrawn by cancel
    output wire                  m_full,
    output wire                  m_valid,
    input  wire                  m_ready,

    //! Verdict of the search input. Always taken, so no ready
    input  wire                  s_verdict_pass,
    input  wire                  s_verdict_valid,

    //! Verdict of the calibration output, always taken. A quick search that a
    //! full one follows gives none
    output wire                  m_verdict_pass,
    output wire                  m_verdict_valid,

    //! Control, levels
    output wire [           1:0] racer,     //! The one that is calibrated
    output wire                  busy,      //! Its rings must run
    output wire                  cancel,    //! 1 ends the search
    output wire [  N_RACERS-1:0] close,     //! 1 closes a gate

    //! Racers not finished yet, a level
    output wire [  N_RACERS-1:0] cal_busy
);

localparam [1:0] STATE_IDLE   = 2'd0;
localparam [1:0] STATE_ASK    = 2'd1;
localparam [1:0] STATE_SEARCH = 2'd2;

// States of a gate, as in gp_health_gate. The fourth, 0, is closed
localparam [1:0] GATE_TESTING = 2'd1;       // Until 1024 clean bits have come
localparam [1:0] GATE_OPEN    = 2'd2;
localparam [1:0] GATE_FAILED  = 2'd3;       // By a health test or spread check

reg [           1:0]    state_reg;
reg [           1:0]    racer_reg;
reg                     full_reg;
reg                     auto_reg;       //! Nobody has requested this one
reg [  N_RACERS-1:0]    wanted_reg;     //! Requested racers
reg [  N_RACERS-1:0]    wanted_full_reg;
reg [  N_RACERS-1:0]    again_reg;
reg [2*N_RACERS-1:0]    attempts_reg;
reg                     lock_last_reg;

wire working = state_reg != STATE_IDLE;
wire locking = lock && !lock_last_reg;
wire pause   = inhibit && auto_cal;

reg [N_RACERS-1:0] open;
reg [N_RACERS-1:0] testing;
reg [N_RACERS-1:0] broken;

integer j;

always @* begin
    for (j = 0; j < N_RACERS; j = j + 1) begin
        open[j]    = gate_state[2*j+:2] == GATE_OPEN;
        testing[j] = gate_state[2*j+:2] == GATE_TESTING && !manual[j];
        broken[j]  = gate_state[2*j+:2] == GATE_FAILED && !manual[j];
    end
end

reg [N_RACERS-1:0]  racer_hot;
reg [N_RACERS-1:0]  has_attempt;
reg [N_RACERS-1:0]  pick;       //! The next racer, if there is one
reg [         1:0]  pick_number;
reg                 pick_full;

wire [N_RACERS-1:0] request = s_valid ? s_racers : {N_RACERS{1'b0}};
wire [N_RACERS-1:0] ready   = enable & ~manual;
wire [N_RACERS-1:0] failed  = auto_cal ? broken & has_attempt
                                       : {N_RACERS{1'b0}};

wire pick_wanted = |(wanted_reg & ready);
wire pick_again  = |(again_reg & ready);

wire [N_RACERS-1:0] group = (pick_wanted ? wanted_reg :
                             pick_again  ? again_reg : failed) & ready;

integer i;

always @* begin
    racer_hot   = {N_RACERS{1'b0}};
    has_attempt = {N_RACERS{1'b0}};
    pick        = {N_RACERS{1'b0}};
    pick_number = 2'd0;
    pick_full   = 1'b0;
    for (i = N_RACERS - 1; i >= 0; i = i - 1) begin
        racer_hot[i]   = racer_reg == i[1:0];
        has_attempt[i] = attempts_reg[2*i+:2] < ATTEMPTS;
        if (group[i]) begin
            pick        = {N_RACERS{1'b0}};
            pick[i]     = 1'b1;
            pick_number = i[1:0];
            pick_full   = pick_wanted ? wanted_full_reg[i]
                                      : !pick_again && (|attempts_reg[2*i+:2]);
        end
    end
end

wire is_manual = |(manual & racer_hot);
wire is_off    = !(|(enable & racer_hot));

// The gate that would close is open, and another one is not open yet
wire tests = |(testing & enable);
wire hold  = tests && |(pick & open);

wire start = !working && (|group) && !hold && !inhibit && !locking;

// An interrupted calibration starts again, unless it is skipped or LOCK has
// asked for all of them
wire                put_back = (pause || is_off) && working;
wire [N_RACERS-1:0] back     = put_back ? racer_hot : {N_RACERS{1'b0}};
wire [N_RACERS-1:0] started  = start ? pick : {N_RACERS{1'b0}};
wire [N_RACERS-1:0] keep     = locking ? {N_RACERS{1'b0}}
                                       : ~started & ~manual;

wire try_full = !s_verdict_pass && auto_reg && !full_reg;
wire verdict  = state_reg == STATE_SEARCH && s_verdict_valid && !cancel;

integer k;

always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
        state_reg       <= STATE_IDLE;
        racer_reg       <= 2'd0;
        full_reg        <= 1'b0;
        auto_reg        <= 1'b0;
        wanted_reg      <= {N_RACERS{1'b0}};
        wanted_full_reg <= {N_RACERS{1'b0}};
        again_reg       <= {N_RACERS{1'b0}};
        attempts_reg    <= {N_RACERS{2'd0}};
        lock_last_reg   <= 1'b0;
    end else begin
        lock_last_reg <= lock;

        wanted_reg <= request
                      | (keep & (wanted_reg
                                 | (auto_reg ? {N_RACERS{1'b0}} : back)));
        again_reg  <= keep & (again_reg
                              | (auto_reg ? back : {N_RACERS{1'b0}})
                              | (pause ? open | testing
                                       : {N_RACERS{1'b0}}));

        case (state_reg)
            STATE_IDLE: begin
                if (start) begin
                    state_reg <= STATE_ASK;
                    racer_reg <= pick_number;
                    full_reg  <= pick_full;
                    auto_reg  <= !pick_wanted;
                end
            end
            STATE_ASK: begin
                if (m_ready) state_reg <= STATE_SEARCH;
            end
            default: begin  // STATE_SEARCH
                if (verdict) state_reg <= try_full ? STATE_ASK : STATE_IDLE;
                if (verdict && try_full) full_reg <= 1'b1;
            end
        endcase

        if (cancel) state_reg <= STATE_IDLE;

        for (k = 0; k < N_RACERS; k = k + 1) begin
            if (request[k]) begin
                wanted_full_reg[k]   <= s_full;
                attempts_reg[2*k+:2] <= 2'd0;
            end else if (started[k] && !pick_wanted && !pick_again) begin
                attempts_reg[2*k+:2] <= attempts_reg[2*k+:2] + 2'd1;
            end
        end
    end
end

assign racer    = racer_reg;
assign busy     = working || tests;
assign cancel   = working && (locking || pause || is_manual || is_off);

assign close = {N_RACERS{locking}}
               | (pause ? ~manual : {N_RACERS{1'b0}})
               | (state_reg == STATE_ASK ? racer_hot : {N_RACERS{1'b0}});

assign cal_busy = wanted_reg | again_reg | failed | testing
                  | (working ? racer_hot : {N_RACERS{1'b0}});

assign m_full   = full_reg;
assign m_valid  = state_reg == STATE_ASK && !cancel;

assign m_verdict_pass   = s_verdict_pass;
assign m_verdict_valid  = verdict && !try_full;

endmodule

`resetall
