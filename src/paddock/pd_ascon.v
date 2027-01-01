/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*!
 * @title Ascon cipher
 * Complete Ascon-AEAD128 and Ascon-XOF128 of NIST SP 800-232 around
 * [pd_ascon_perm].
 * It adds start values, key, padding, tag and erasing. All streams carry one
 * bit per beat, the lowest bit of the first byte first.
 *
 *   encrypt  start, nonce, associated data, text --> text out, tag out
 *   decrypt  start, nonce, associated data, text, tag --> text out, tag right?
 *   XOF      start, message --> output without end, until stop: into the slot,
 *            or out with s_xof_out
 *   fill     start, 128 bits --> into the slot
 *
 * The key slot is a latch_shift of 128 bits outside. It moves with the beats of
 * this block: once around for each use of the key, or taking new bits.
 *
 * Each part of the data except the nonce and the tag is closed by an end beat,
 * which carries no bit. A part may be empty.
 *
 * Look: a sender without room for the output can first look at the keystream
 * of a block, XOR it with the text itself, and send the text afterwards. A look
 * changes nothing. It may stop early, and the rest of the turn is made here.
 *
 * Everything but the slot is erased after every operation and after a stop.
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module pd_ascon #(
    parameter GROUP = 4     //! Bits per spare latch, see [latch_shift]
)(
    input  wire           clk,
    input  wire           rst_n,

    //! Start, taken when idle
    input  wire [    1:0] s_cmd_op,         //! CMD_* below
    input  wire           s_cmd_valid,
    input  wire           s_xof_out,        //! Level: XOF output goes out
    output wire           s_cmd_ready,      //! Also the idle flag

    //! Stop. Waits for a permutation, and until the slot is back in its place
    input  wire           s_stop_valid,
    output wire           s_stop_ready,

    //! Data bits
    input  wire           s_data_bit,
    input  wire           s_data_end,       //! Closes the part, carries no bit
    input  wire           s_data_look,      //! Only while can_look
    input  wire           s_data_key,       //! XOF: bits from the slot
    input  wire           s_data_valid,
    output wire           s_data_ready,

    //! Text, keystream, tag or XOF, never bits for the slot. Valid lasts one
    //! clock. Ready asks for a bit, and may only fall after one
    output wire           m_data_bit,
    output wire           m_data_valid,
    input  wire           m_data_ready,

    //! Key slot, straight to a [latch_shift]
    output wire           slot_copy,
    output wire [GROUP:1] slot_move,
    output wire           slot_d,
    /* verilator lint_off UNOPTFLAT */  // The latches of a slot break the ring
    input  wire           slot_old,
    /* verilator lint_on UNOPTFLAT */

    //! State, levels
    output wire [    1:0] op,               //! CMD_FILL after a stop
    output wire           need_data,        //! Waits for data, or next
    output wire           in_part,          //! Data that an end beat closes
    output wire           can_look,
    output wire           filling,          //! New bits go into the slot
    output wire           busy,             //! A permutation runs or comes next
    output wire           turn,             //! 1 for one clock after each block
    output wire           tag_ok            //! Idle after a tag that was right
);

localparam [1:0]
    CMD_XOF  = 2'd0,
    CMD_FILL = 2'd1,
    /* verilator lint_off UNUSEDPARAM */  // Listed for the reader
    CMD_ENC = 2'd2,
    /* verilator lint_on UNUSEDPARAM */
    CMD_DEC = 2'd3;

localparam [3:0]
    STATE_IDLE     = 4'd0,
    STATE_LOAD     = 4'd1,      // Start value, key and nonce, or zeros
    STATE_KEY_A    = 4'd2,      // Key after the first permutation
    STATE_AD_FIRST = 4'd3,      // Associated data, none so far
    STATE_AD       = 4'd4,      // More associated data
    STATE_SEP      = 4'd5,      // Marks the end of the associated data
    STATE_TEXT     = 4'd6,      // Text, or the message of XOF
    STATE_KEY_B    = 4'd7,      // Key before the last permutation
    STATE_TAG      = 4'd8,      // Sends or checks the tag
    STATE_SQUEEZE  = 4'd9,      // XOF output
    STATE_ERASE    = 4'd10,
    STATE_FILL     = 4'd11;     // New bits for the slot

// These are no rows. They only move the delay lines of the linear layer.
// Erasing goes from 7 over 0 to 5. Its first turn is short after a stop inside
// a row. A fill goes over 5 and 6, while the state is 0
localparam [2:0]
    ROW_LINE  = 3'd5,
    ROW_FILL  = 3'd6,
    ROW_ERASE = 3'd7;

localparam [63:0]
    IV_AEAD = 64'h0000_1000_808C_0001,
    IV_XOF  = 64'h0000_0800_00CC_0003;

reg [3:0]   state_reg;
reg [1:0]   op_reg;
reg [2:0]   row_reg;
reg         perm_reg;       //! A permutation comes before the next bit
reg         fill_reg;       //! The part is closed, zeros fill the block
reg         look_reg;       //! This turn over the block is a look
reg         wrong_reg;      //! A bit of the tag was wrong

wire xof = op_reg == CMD_XOF;
wire dec = op_reg == CMD_DEC;

wire in_load    = state_reg == STATE_LOAD;
wire in_ad      = state_reg == STATE_AD_FIRST || state_reg == STATE_AD;
wire in_text    = state_reg == STATE_TEXT;
wire in_tag     = state_reg == STATE_TAG;
wire in_squeeze = state_reg == STATE_SQUEEZE;
wire in_erase   = state_reg == STATE_ERASE;

wire [5:0] index;       //! Position in the row, counted by the core

wire stop = s_stop_valid;

// Where the next bit comes from. Whole turns of the slot are used, also here
wire use_part = (in_ad || in_text) && !fill_reg;
wire use_key    = (in_load && !xof && (row_reg == 3'd1 || row_reg == 3'd2)) ||
                  state_reg == STATE_KEY_A || state_reg == STATE_KEY_B ||
                  in_tag || (use_part && s_data_key);
wire use_data   = (in_load && !xof && row_reg >= 3'd3) || use_part ||
                  (in_tag && dec) || state_reg == STATE_FILL;

// Associated data that ends before it began needs no block at all
wire no_ad      = state_reg == STATE_AD_FIRST && index == 6'd0 &&
                  row_reg == 3'd0 && s_data_end;

// Other data waits until an unfinished look has gone round
wire look      = in_text && !xof && s_data_look;
wire look_rest = use_part && look_reg && !look;
wire part_end  = use_part && !look_rest && s_data_end;

// Beats that send a bit out
wire send = (in_text && !xof && use_part && !look_rest && !part_end) ||
            (in_tag && !dec) || (in_squeeze && s_xof_out);

wire iv_bit   = xof ? IV_XOF[index] : IV_AEAD[index];
wire data_bit = part_end || (s_data_bit && !look && !look_rest);

reg word_bit;

always @* begin
    word_bit = 1'b0;
    if (in_load && row_reg == 3'd0)  word_bit = iv_bit;
    else if (use_key)                word_bit = slot_old;
    else if (use_data)               word_bit = data_bit;
    else if (state_reg == STATE_SEP) word_bit = &index;
end

wire word_load  = in_load || in_erase ||
                  (in_text && dec && use_part && !part_end && !look &&
                   !look_rest);

// With a stop only the slot goes on, and nothing else is waited for
wire word_valid = stop ? use_key :
                  state_reg != STATE_IDLE && !no_ad &&
                  (!use_data || s_data_valid) && (!send || m_data_ready);

wire            perm_ready;
wire            perm_busy;
wire            word_ready;
wire            mixed;      //! Old bit of the row XOR the new one
wire [GROUP:1]  word_move;

wire skip_ad = no_ad && s_data_valid && !stop;

pd_ascon_perm #(
    .GROUP          (GROUP)
) perm_inst (
    // Clock and reset
    .clk            (clk),
    .rst_n          (rst_n),

    // Permutation. It goes before a waiting bit
    .s_perm_long    (xof || state_reg == STATE_KEY_A || in_tag),
    .s_perm_valid   (perm_reg && !stop),
    .s_perm_ready   (perm_ready),

    // Next bit
    .s_word_row     (row_reg),
    .s_word_load    (word_load),
    .s_word_bit     (word_bit),
    .s_word_valid   (word_valid),
    .s_word_ready   (word_ready),

    // Old bit XOR new bit, and its position
    .m_word_mixed   (mixed),
    .m_word_index   (index),

    // Phases for the slot
    .copy           (slot_copy),
    .m_word_move    (word_move),

    // State
    .busy           (perm_busy)
);

// A stop goes before everything else, but the slot first goes round
assign s_cmd_ready  = perm_ready && state_reg == STATE_IDLE;
assign s_stop_ready = perm_ready && !use_key;

assign s_data_ready = (word_ready && use_data && !look_rest) || skip_ad;
assign m_data_bit   = mixed;
assign m_data_valid = word_ready && send;

// The state is 0 during a fill, so mixed is the new bit then too
assign filling      = (in_squeeze && !s_xof_out) || state_reg == STATE_FILL;
assign slot_move    = word_move & {GROUP{use_key || filling}};
assign slot_d       = filling ? mixed : slot_old;

assign busy = perm_busy || perm_reg;

// Last row of the turn, and whether the part is closed
reg [2:0] row_last;

always @* begin
    case (state_reg)
        STATE_AD_FIRST: row_last = 3'd1;
        STATE_AD:       row_last = 3'd1;
        STATE_TEXT:     row_last = xof ? 3'd0 : 3'd1;
        STATE_SQUEEZE:  row_last = 3'd0;
        STATE_KEY_B:    row_last = 3'd3;
        STATE_ERASE:    row_last = ROW_LINE;
        STATE_FILL:     row_last = ROW_FILL;
        default:        row_last = 3'd4;
    endcase
end

wire turn_end = word_ready && index == 6'd63 && row_reg == row_last;
wire closed   = fill_reg || part_end;

always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
        state_reg <= STATE_IDLE;
        op_reg    <= CMD_FILL;
        row_reg   <= 3'd0;
        perm_reg  <= 1'b0;
        fill_reg  <= 1'b0;
        look_reg  <= 1'b0;
        wrong_reg <= 1'b0;
    end else begin
        if (perm_ready) perm_reg <= 1'b0;

        if (word_ready) begin
            if (index == 6'd63) row_reg <= row_reg + 3'd1;

            if (part_end) fill_reg <= 1'b1;
            if (look) look_reg <= 1'b1;
            if (in_tag && dec && (mixed ^ s_data_bit)) begin
                wrong_reg <= 1'b1;
            end
        end

        if (turn_end) begin
            row_reg  <= 3'd0;
            fill_reg <= 1'b0;
            look_reg <= 1'b0;

            case (state_reg)
                STATE_LOAD: begin
                    state_reg <= xof ? STATE_TEXT : STATE_KEY_A;
                    row_reg   <= xof ? 3'd0 : 3'd3;
                    perm_reg  <= 1'b1;
                end
                STATE_KEY_A: state_reg <= STATE_AD_FIRST;
                STATE_AD_FIRST, STATE_AD: begin
                    state_reg <= closed ? STATE_SEP : STATE_AD;
                    row_reg   <= closed ? 3'd4 : 3'd0;
                    perm_reg  <= 1'b1;
                end
                STATE_SEP: state_reg <= STATE_TEXT;
                STATE_TEXT: if (!look_reg) begin
                    perm_reg <= !closed || xof;
                    if (closed) begin
                        state_reg <= xof ? STATE_SQUEEZE : STATE_KEY_B;
                        row_reg   <= xof ? 3'd0 : 3'd2;
                    end
                end
                STATE_KEY_B: begin
                    state_reg <= STATE_TAG;
                    row_reg   <= 3'd3;
                    perm_reg  <= 1'b1;
                end
                STATE_TAG: begin
                    state_reg <= STATE_ERASE;
                    row_reg   <= ROW_ERASE;
                end
                STATE_SQUEEZE: perm_reg  <= 1'b1;
                default:       state_reg <= STATE_IDLE;     // Erased or filled
            endcase
        end

        if (skip_ad) begin
            state_reg <= STATE_SEP;
            row_reg   <= 3'd4;
        end

        if ((s_cmd_valid && s_cmd_ready) || (stop && s_stop_ready)) begin
            state_reg <= stop ? STATE_ERASE :
                         s_cmd_op == CMD_FILL ? STATE_FILL : STATE_LOAD;
            op_reg <= stop ? CMD_FILL : s_cmd_op;
            row_reg   <= stop ? ROW_ERASE :
                         s_cmd_op == CMD_FILL ? ROW_LINE : 3'd0;
            perm_reg  <= 1'b0;
            fill_reg  <= 1'b0;
            look_reg  <= 1'b0;
            wrong_reg <= 1'b0;
        end
    end
end

assign op           = op_reg;
assign need_data    = use_data;
assign in_part      = use_part;
assign can_look  = in_text && !xof && use_part &&
                   (look_reg || (index == 6'd0 && row_reg == 3'd0));

assign tag_ok   = state_reg == STATE_IDLE && dec && !wrong_reg;
assign turn     = turn_end;

endmodule

`resetall
