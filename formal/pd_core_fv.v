/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * Proof for the control of Paddock: pd_ctrl, pd_ascon and the control part of
 * pd_ascon_perm, inside pd_core. See formal/README.md.
 *
 * latch_shift is replaced, so every bit from a slot or the state can be
 * anything. The proof follows where the bits go, not what they are.
 */

`resetall
`timescale 1ns / 1ps
`default_nettype none

module pd_core_fv
(
    input wire          clk,
    input wire          active,
    input wire [   7:0] s_wr_axis_tdata,
    input wire          s_wr_axis_tvalid,
    input wire          m_rd_axis_tready,
    input wire          s_rand_axis_tdata,
    input wire          s_rand_axis_tvalid,
    input wire          alarm
);

reg rst_n = 1'b0;

always @(posedge clk) rst_n <= 1'b1;

pd_core
dut (
    .clk                (clk),
    .rst_n              (rst_n),
    .active             (active),
    .s_wr_axis_tdata    (s_wr_axis_tdata),
    .s_wr_axis_tvalid   (s_wr_axis_tvalid),
    .m_rd_axis_tready   (m_rd_axis_tready),
    .s_rand_axis_tdata  (s_rand_axis_tdata),
    .s_rand_axis_tvalid (s_rand_axis_tvalid),
    .alarm              (alarm)
);

/* ****************************************************************************
 * Signals inside
 * ************************************************************************* */
localparam [1:0]
    OP_XOF  = 2'd0,
    OP_FILL = 2'd1,
    OP_ENC  = 2'd2;

// All commands below ENC that start something fill a slot
localparam [2:0]
    CMD_ZERO = 3'd1,
    CMD_ENC  = 3'd6;

// States of pd_ascon
localparam [3:0]
    IDLE     = 4'd0,
    LOAD     = 4'd1,
    KEY_A    = 4'd2,
    AD_FIRST = 4'd3,
    AD       = 4'd4,
    SEP      = 4'd5,
    TEXT     = 4'd6,
    KEY_B    = 4'd7,
    TAG      = 4'd8,
    SQUEEZE  = 4'd9,
    ERASE    = 4'd10,
    FILL     = 4'd11;

localparam [1:0] BYTE_HOST = 2'd2;

// pd_core
wire        idle;       //= dut.cmd_ready
wire [1:0]  op;         //= dut.op
wire        out_valid;  //= dut.out_valid
wire        filling;    //= dut.filling
wire        slot;       //= dut.slot
wire [4:1]  slot_move;  //= dut.slot_move

// pd_ctrl
wire        start;      //= dut.ctrl_inst.start
wire        random;     //= dut.ctrl_inst.random
wire        can_read;   //= dut.ctrl_inst.can_read
wire [1:0]  byte_state; //= dut.ctrl_inst.state_reg
wire [4:0]  turn;       //= dut.ctrl_inst.turn_reg
wire        end_beat;   //= dut.ctrl_inst.end_reg
wire        stopping;   //= dut.ctrl_inst.stop_reg
wire        other;      //= dut.ctrl_inst.other_reg
wire        stream;     //= dut.ctrl_inst.stream_reg
wire        new_slot;   //= dut.ctrl_inst.slot_reg
wire [1:0]  full;       //= dut.ctrl_inst.full_reg
wire [1:0]  parent;     //= dut.ctrl_inst.parent_reg

// pd_ascon
wire [3:0]  state;      //= dut.ascon_inst.state_reg
wire [2:0]  row;        //= dut.ascon_inst.row_reg
wire        use_key;    //= dut.ascon_inst.use_key
wire        look;       //= dut.ascon_inst.look_reg
wire        fill;       //= dut.ascon_inst.fill_reg
wire        perm;       //= dut.ascon_inst.perm_reg

// pd_ascon_perm
wire [2:0]  phase;      //= dut.ascon_inst.perm_inst.phase_reg
wire [7:0]  shift;      //= dut.ascon_inst.perm_inst.shift_reg
wire        busy;       //= dut.ascon_inst.perm_inst.busy_reg

wire xof    = op == OP_XOF;
wire aead   = op[1];
wire active_core = state != IDLE;

// A new key is on its way into new_slot
wire making = (xof && !stream) || state == FILL;

/* ****************************************************************************
 * What has happened so far
 * ************************************************************************* */
// Shifts of each slot, modulo its 128 bits. A new fill replaces all bits, so
// they count from its start. Each phase must come once and in order
reg [6:0]   place_reg   [0:1];
reg [2:0]   next_reg    [0:1];      // Phase that a slot waits for, 1 to 4
reg         order_reg;              // They always came in order
reg         alarm_reg;              // Alarm while random bits were in use
reg [1:0]   full_last_reg;
reg [1:0]   parent_last_reg;        // Full, and a parent
reg [2:0]   cmd_last_reg;

integer i;

always @(posedge clk) begin
    if (!rst_n) begin
        order_reg <= 1'b1;
        alarm_reg <= 1'b0;
    end else if (start) begin
        alarm_reg <= 1'b0;
    end else if (random && alarm) begin
        alarm_reg <= 1'b1;
    end

    for (i = 0; i < 2; i = i + 1) begin
        if (!rst_n) begin
            place_reg[i] <= 7'd0;
            next_reg[i]  <= 3'd1;
        end else if (slot == i && slot_move != 4'd0) begin
            if (slot_move != 4'd1 << (next_reg[i] - 3'd1)) order_reg <= 1'b0;
            next_reg[i] <= next_reg[i] == 3'd4 ? 3'd1 : next_reg[i] + 3'd1;
            if (slot_move[4]) place_reg[i] <= place_reg[i] + 7'd1;
        end else if (start && s_wr_axis_tdata[2:0] < CMD_ENC
                     && !s_wr_axis_tdata[6] && s_wr_axis_tdata[3] == i) begin
            place_reg[i] <= 7'd0;
        end
    end

    full_last_reg   <= rst_n ? full : 2'd0;
    parent_last_reg <= rst_n ? full & parent : 2'd0;
    cmd_last_reg    <= s_wr_axis_tdata[2:0];
end

/* ****************************************************************************
 * Properties. The numbers are the rules in docs/design/architecture_paddock.md
 * ************************************************************************* */
// A full slot is exactly back in its place when the core is idle, whenever a
// stop came
wire p_slot_0_in_place = !idle || !full[0] || place_reg[0] == 7'd0;
wire p_slot_1_in_place = !idle || !full[1] || place_reg[1] == 7'd0;
wire p_slot_phases     = order_reg;

// Rule 1: a bit of a slot only goes out as part of a tag, XOR the state
wire p_slot_only_in_tag = !(out_valid && use_key) || (op == OP_ENC && state == TAG);

// Rule 1: the bits of a new key never go out, and the host can read nothing
wire p_new_key_stays_inside = !(out_valid && filling) &&
                              !(can_read && !idle && !aead && !stream);

// Rule 1: XOF output goes out only in the stream, which is no DERIVE. No bit of
// a slot goes into the stream or out of it, and no slot changes meanwhile
wire p_xof_out_is_stream  = !(out_valid && xof) || (stream && !other);
wire p_stream_off_slots   = !stream || (!use_key && !filling && slot_move == 4'd0);
wire p_stream_keeps_keys  = !stream || (full == full_last_reg &&
                            (full & parent) == parent_last_reg);

// An alarm ends the stream
wire p_alarm_ends_stream = !(stream && alarm_reg) || stopping;

// A message uses a data key. DERIVE uses a parent key, from the other slot
wire p_message_needs_data_key = !(use_key && aead) || (full[slot] && !parent[slot]);
wire p_derive_needs_parent    = !(use_key && xof) ||
                                (full[slot] && parent[slot] && other && slot != new_slot);

// Only ZERO removes a parent key
wire p_parent_until_zero = (parent_last_reg & ~(full & parent)) == 2'd0 ||
                           cmd_last_reg == CMD_ZERO;

// Rule 2: a random key that saw an alarm never becomes usable
wire p_alarm_spoils_key = (full & ~full_last_reg) == 2'd0 || !alarm_reg;

// Rule 8: a slot is not usable while it is being filled
wire p_not_full_while_filling = !filling || !full[slot];

/* ****************************************************************************
 * Helpers: which states can be reached
 * ************************************************************************* */
wire resting = phase == 3'd0 && shift == 8'd0 && !busy;

// Counters of pd_ascon_perm
wire h_phase  = phase <= 3'd5;
wire h_shift  = busy || shift < 8'd64;
wire h_perm   = !perm || resting;
wire h_idle   = active_core || (resting && !perm && !xof);
wire h_busy   = !busy || !(state == LOAD || state == ERASE || state == FILL);

// Rows and operation of each state
wire h_state    = state <= FILL && byte_state != 2'd3;
wire h_load     = state != LOAD || (op != OP_FILL && row <= 3'd4);
wire h_key_tag  = !(state == KEY_A || state == TAG) ||
                  (aead && (row == 3'd3 || row == 3'd4));
wire h_ad       = !(state == AD_FIRST || state == AD) || (aead && row <= 3'd1);
wire h_sep      = state != SEP || (aead && row == 3'd4);
wire h_text     = state != TEXT || (aead ? row <= 3'd1 : xof && row == 3'd0);
wire h_key_b    = state != KEY_B || (aead && (row == 3'd2 || row == 3'd3));
wire h_squeeze  = state != SQUEEZE || (xof && row == 3'd0);
wire h_erase    = state != ERASE || (!xof && row != 3'd6);
wire h_fill     = state != FILL ||
                  (op == OP_FILL && (row == 3'd5 || row == 3'd6) && !alarm_reg);

// Turns of a new key
wire [4:0] turn_first = other ? 5'd4 : stream ? 5'd30 : 5'd0;
wire [4:0] turn_done  = stream ? 5'd14 : 5'd12;

wire h_turn_load    = !(xof && state == LOAD) || turn == turn_first;
wire h_turn_text    = !(xof && state == TEXT) || (turn <= 5'd9 &&
                      turn > turn_first) || (stream && (turn == 5'd31 ||
                      turn <= 5'd9));
wire h_turn_squeeze = !(xof && state == SQUEEZE) || (turn >= 5'd10 &&
                      turn < turn_done) || (turn == turn_done && resting);
wire h_xof_closed   = !xof || (!look && (!fill || (state == TEXT && turn == 5'd9)));
wire h_stream       = !stream || (!other && (xof || state == ERASE || idle) &&
                      state != FILL);
wire h_end_beat     = !end_beat || (aead && !fill && (state == AD_FIRST ||
                      state == AD || state == TEXT));

// Slots, and the byte for the host
wire h_message  = !(aead && active_core && state != ERASE) ||
                  (full[new_slot] && !parent[new_slot]);
wire h_making   = !making || !full[new_slot];
wire h_derive   = !(xof && other) || (full[!new_slot] && parent[!new_slot]);
wire h_byte     = byte_state != BYTE_HOST || aead || stream;
wire h_alarm    = !(xof && alarm_reg) || stopping;

// Where the slot in use stands, from the state of the core
wire        moving  = use_key || filling;
wire [5:0]  index   = busy ? 6'd0 : shift[5:0];
reg         second;     // In the second half of the slot
reg  [6:0]  place;
reg  [2:0]  next;

always @* begin
    case (state)
        LOAD, KEY_B:   second = row == (state == LOAD ? 3'd2 : 3'd3);
        KEY_A, TAG:    second = row == 3'd4;
        FILL:          second = row == 3'd6;
        default:       second = turn[0];
    endcase

    place = 7'd0;
    next  = 3'd1;
    if (moving && active_core) begin
        place = {second, index} + {6'd0, !busy && phase == 3'd5};
        if (!busy && phase >= 3'd1 && phase <= 3'd4) next = phase;
    end
end

wire [6:0] place_0 = slot ? 7'd0 : place;
wire [6:0] place_1 = slot ? place : 7'd0;

wire h_place_0 = !(full[0] || (making && !new_slot)) || place_reg[0] == place_0;
wire h_place_1 = !(full[1] || (making && new_slot)) || place_reg[1] == place_1;
wire h_next_0  = next_reg[0] == (slot ? 3'd1 : next);
wire h_next_1  = next_reg[1] == (slot ? next : 3'd1);

endmodule

`resetall
