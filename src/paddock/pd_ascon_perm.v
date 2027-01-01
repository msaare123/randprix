/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*!
 * @title Ascon permutation
 * Ascon state and permutation of NIST SP 800-232, made as small as possible:
 * everything moves one bit at a time.
 *
 *   state  five rows of 64 bits, each a shift register of its own
 *   words  the outside goes over one row, bit 0 first. It gets the old bits
 *          XOR the new ones, and either this or the new bits alone are kept.
 *          Always 64 beats, then the row is back in its place
 *   perm   8 or 12 rounds. A round has four passes: the S-box over all rows,
 *          then the linear layer over rows 0 and 2, 1 and 4, and 3
 *
 * Keys, padding and start values come from outside, as words.
 *
 * The linear layer XORs three bits of a row for each new bit. Some of them
 * would be overwritten too early, so the new bits wait in a delay line of 32.
 * There are two lines, so two rows go at once:
 *
 *   shifts 0 to 31    the row turns, the first 32 new bits fill the line
 *   shifts 32 to 95   the new bits go from the line into the row
 *   shifts 96 to 134  rows 1 and 4 only: turn on until bit 0 is back in place
 *
 * A shift takes GROUP + 1 clocks, a round 391 shifts. To erase everything,
 * load zeros into all rows, and then 64 more into row 5. That is no row, but
 * the delay lines move and get cleared.
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module pd_ascon_perm #(
    parameter GROUP = 4     //! Bits per spare latch, see [latch_shift]
)(
    input  wire           clk,
    input  wire           rst_n,

    //! Permutation command. Ready again means that it has finished
    input  wire           s_perm_long,      //! 1 = 12 rounds, 0 = 8 rounds
    input  wire           s_perm_valid,
    output wire           s_perm_ready,

    //! Word bits, one per beat. A permutation goes first
    input  wire [    2:0] s_word_row,       //! 0 to 4. 5 to 7: delay lines
    input  wire           s_word_load,      //! 1 = replace the bit, 0 = XOR
    input  wire           s_word_bit,
    input  wire           s_word_valid,
    output wire           s_word_ready,

    //! Old bit of the row XOR the new one, while s_word_ready is 1, and its
    //! position
    output wire           m_word_mixed,
    output wire [    5:0] m_word_index,

    //! Phases of the word beats for more registers of [latch_shift] outside
    output wire           copy,
    output wire [GROUP:1] m_word_move,

    //! Level: a permutation runs
    output wire           busy
);

// Clocks of a shift. Phases 0 to GROUP ask for the phases of latch_shift.
// The last of those happens in PHASE_LAST, which ends the shift
localparam PHASE_BITS = GROUP > 6 ? 4 : 3;

localparam [PHASE_BITS-1:0]
    PHASE_COPY = 0,
    PHASE_ONE  = 1,
    PHASE_LAST = GROUP + 1;

// Passes of a round. The linear layer goes over the rows in the name
localparam [2:0]
    PASS_0_2  = 3'd0,
    PASS_1_4  = 3'd1,
    PASS_3    = 3'd3,
    PASS_SBOX = 3'd5;

localparam [3:0] ROUND_LAST = 4'd11;

reg [PHASE_BITS-1:0]    phase_reg;
reg                     busy_reg;       //! A permutation runs
reg [           2:0]    pass_reg;
reg [           7:0]    shift_reg;      //! Shifts of this pass or word so far
reg [           3:0]    round_reg;      //! 0 to 11, eight rounds start at 4

wire word_start = s_word_valid && !s_perm_valid;

wire        sbox     = busy_reg && pass_reg == PASS_SBOX;
wire [2:0]  row      = busy_reg ? pass_reg : s_word_row;
wire        pass_0_2 = busy_reg && pass_reg == PASS_0_2;
wire        pass_1_4 = busy_reg && pass_reg == PASS_1_4;

// Rows 0, 1 and 3 use delay line A, rows 2 and 4 line B. Row 4 is on it now
wire line_b_4 = row[2] || pass_1_4;

// Last shift of the pass
wire pass_end = shift_reg == (!busy_reg || sbox ? 8'd63 :
                               pass_1_4 ? 8'd134 : 8'd95);

// The spare latches may always copy, so all registers share one gate
clock_gate copy_gate_inst (
    // Clock
    .clk    (clk),

    // Before every shift. Not right after a word bit: the outside reads the
    // bit at the end of that clock
    .en     (busy_reg ? phase_reg == PHASE_COPY || phase_reg == PHASE_LAST :
             phase_reg == PHASE_COPY && word_start),

    // To all shift registers
    .gclk   (copy)
);

wire [GROUP:1] move;    //! Phase 1 to GROUP

wire [ 4:0] row_in;     //! New bit 63 of each row
wire [ 4:0] row_moves;
wire [63:0] x[0:4];     //! The rows as they were before the shift

genvar i;

generate
    for (i = 1; i <= GROUP; i = i + 1) begin : g_move
        assign move[i] = phase_reg == i;
    end

    for (i = 0; i < 5; i = i + 1) begin : g_row
        latch_shift #(
            .WIDTH(64),
            .GROUP(GROUP)
        ) row_inst (
            // Clock and reset
            .clk    (clk),
            .rst_n  (rst_n),

            // Phases
            .copy   (copy),
            .move   (move & {GROUP{row_moves[i]}}),

            // New bit
            .d      (row_in[i]),

            // Old bits
            .old    (x[i])
        );
    end
endgenerate

// The S-box moves all rows, a word only one
assign row_moves = {5{sbox}} | 5'd1 << row |
                   {pass_1_4, 1'b0, pass_0_2, 2'b00};

assign m_word_move = move & {GROUP{!busy_reg}};

// S-box, on bit 0 of all rows. The round constant goes into bits 0 to 7 of
// row 2: the round number, then its inverse
wire constant   = shift_reg[6:3] == 4'd0 &&
                  (round_reg[shift_reg[1:0]] ^ shift_reg[2]);

wire a0 = x[0][0] ^ x[4][0];
wire a1 = x[1][0];
wire a2 = x[2][0] ^ x[1][0] ^ constant;
wire a3 = x[3][0];
wire a4 = x[4][0] ^ x[3][0];

wire b0 = a0 ^ (~a1 & a2);
wire b1 = a1 ^ (~a2 & a3);
wire b2 = a2 ^ (~a3 & a4);
wire b3 = a3 ^ (~a4 & a0);
wire b4 = a4 ^ (~a0 & a1);

// Linear layer. Rows 1 and 4 start 25 bits later, so that no bit is needed
// more than 32 shifts ahead
reg [2:0] taps_a;

always @* begin
    case (row)
        3'd0:    taps_a = {x[0][0], x[0][19], x[0][28]};
        3'd1:    taps_a = {x[1][0], x[1][22], x[1][25]};
        default: taps_a = {x[3][0], x[3][10], x[3][17]};
    endcase
end

wire [2:0] taps_b = line_b_4 ? {x[4][2], x[4][25], x[4][32]} :
                               {x[2][0], x[2][1],  x[2][6]};

// Delay lines. They move with every shift, which also lets words clear them
/* verilator lint_off UNUSEDSIGNAL */  // Only the oldest bit leaves a line
wire [31:0] line[0:1];
/* verilator lint_on UNUSEDSIGNAL */

wire [1:0] line_in = {^taps_b, ^taps_a};

generate
    for (i = 0; i < 2; i = i + 1) begin : g_line
        latch_shift #(
            .WIDTH  (32),
            .GROUP  (GROUP)
        ) line_inst (
            // Clock and reset
            .clk    (clk),
            .rst_n  (rst_n),

            // Phases
            .copy   (copy),
            .move   (move),

            // New bit of the linear layer
            .d      (line_in[i]),

            // The same bit, 32 shifts later
            .old    (line[i])
        );
    end
endgenerate

// Bit 0 of the row on each line
wire first_a = row == 3'd0 ? x[0][0] : row == 3'd1 ? x[1][0] : x[3][0];
wire first_b = line_b_4 ? x[4][0] : x[2][0];

// The one XOR for data, key, keystream and tag
wire first = row == 3'd2 || row[2] ? first_b : first_a;
assign m_word_mixed = first ^ s_word_bit;

// Shifts 32 to 95 take the delay lines. All others of a permutation turn the
// row
wire from_line = shift_reg[6] ^ shift_reg[5];
wire word_bit  = s_word_load ? s_word_bit : m_word_mixed;
wire new_a     = !busy_reg ? word_bit : from_line ? line[0][0] : first_a;
wire new_b     = !busy_reg ? word_bit : from_line ? line[1][0] : first_b;

assign row_in = sbox ? {b4, b3 ^ b2, ~b2, b1 ^ b0, b0 ^ b4} :
                       {new_b, new_a, new_b, new_a, new_a};

always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
        phase_reg <= PHASE_COPY;
        busy_reg  <= 1'b0;
        pass_reg  <= PASS_SBOX;
        shift_reg <= 8'd0;
        round_reg <= 4'd0;
    end else begin
        if (phase_reg == PHASE_LAST) begin
            phase_reg <= busy_reg ? PHASE_ONE : PHASE_COPY;
        end else if (phase_reg != PHASE_COPY || busy_reg || word_start) begin
            phase_reg <= phase_reg + PHASE_ONE;
        end

        if (s_perm_valid && s_perm_ready) begin
            busy_reg  <= 1'b1;
            round_reg <= s_perm_long ? 4'd0 : 4'd4;
        end

        if (phase_reg == PHASE_LAST) begin
            shift_reg <= pass_end ? 8'd0 : shift_reg + 8'd1;
        end

        if (busy_reg && phase_reg == PHASE_LAST) begin
            if (pass_end) begin
                pass_reg <= sbox ? PASS_0_2 : pass_0_2 ? PASS_1_4 :
                            pass_1_4 ? PASS_3 : PASS_SBOX;
            end

            // Row 3 ends the round
            if (pass_end && pass_reg == PASS_3) begin
                round_reg <= round_reg + 4'd1;
                if (round_reg == ROUND_LAST) begin
                    busy_reg  <= 1'b0;
                    phase_reg <= PHASE_COPY;
                end
            end
        end
    end
end

assign s_perm_ready = !busy_reg && phase_reg == PHASE_COPY;
assign s_word_ready = !busy_reg && phase_reg == PHASE_LAST;

assign m_word_index = shift_reg[5:0];
assign busy         = busy_reg;

endmodule

`resetall
