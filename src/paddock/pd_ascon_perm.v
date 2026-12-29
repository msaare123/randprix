/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * Ascon state and permutation of NIST SP 800-232, made as small as possible:
 * everything moves one bit at a time.
 *
 *   state  five rows of 64 bits, each a shift register of its own
 *   words  the outside goes over one row, bit 0 first. It gets the old bits
 *          XOR the new ones, and either this or the new bits alone are kept.
 *          Always 64 beats, then the row is back in its place
 *   perm   8 or 12 rounds. A round has six passes: the S-box over all rows,
 *          then the linear layer over one row after the other
 *
 * Keys, padding and start values come from outside, as words.
 *
 * The linear layer XORs three bits of a row for each new bit. Some of them
 * would be overwritten too early, so the new bits wait in a delay line of 32:
 *
 *   shifts 0 to 31    the row turns, the first 32 new bits fill the line
 *   shifts 32 to 95   the new bits go from the line into the row
 *   shifts 96 to 134  rows 1 and 4 only: turn on until bit 0 is back in place
 *
 * A shift takes GROUP + 1 clocks, a round 622 shifts. To erase everything,
 * load zeros into all rows, and then 64 more into row 5. That is no row, but
 * the delay line moves and gets cleared.
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module pd_ascon_perm #(
    parameter GROUP = 4     // Bits per spare latch, see latch_shift
)(
    input  wire           clk,
    input  wire           rst_n,

    // Permutation command. Ready again means that it has finished
    input  wire           s_perm_long,      // 1 = 12 rounds, 0 = 8 rounds
    input  wire           s_perm_valid,
    output wire           s_perm_ready,

    // Word bits, one per beat. A permutation goes first
    input  wire [    2:0] s_word_row,       // 0 to 4. 5 to 7: delay line
    input  wire           s_word_load,      // 1 = replace the bit, 0 = XOR
    input  wire           s_word_bit,
    input  wire           s_word_valid,
    output wire           s_word_ready,

    // Old bit of the row XOR the new one, while s_word_ready is 1, and its
    // position
    output wire           m_word_mixed,
    output wire [    5:0] m_word_index,

    // Phases of the word beats for more registers of latch_shift outside
    output wire           copy,
    output wire [GROUP:1] m_word_move,

    // Level: a permutation runs
    output wire           busy
);

// Clocks of a shift. Phases 0 to GROUP ask for the phases of latch_shift.
// The last of those happens in PHASE_LAST, which ends the shift
localparam PHASE_BITS = GROUP > 6 ? 4 : 3;

localparam [PHASE_BITS-1:0]
    PHASE_COPY = 0,
    PHASE_ONE  = 1,
    PHASE_LAST = GROUP + 1;

// Passes of a round. 0 to 4 are the linear layer of that row
localparam [2:0] PASS_SBOX = 3'd5;

localparam [3:0] ROUND_LAST = 4'd11;

reg [PHASE_BITS-1:0]    phase_reg;
reg                     busy_reg;       // A permutation runs
reg [           2:0]    pass_reg;
reg [           7:0]    shift_reg;      // Shifts of this pass or word so far
reg [           3:0]    round_reg;      // 0 to 11, eight rounds start at 4

wire word_start = s_word_valid && !s_perm_valid;

wire        sbox   = busy_reg && pass_reg == PASS_SBOX;
wire [2:0]  row    = busy_reg ? pass_reg : s_word_row;
wire        turned = row == 3'd1 || row == 3'd4;    // Needs shifts 96 to 134

// Last shift of the pass
wire pass_end = shift_reg == (!busy_reg || sbox ? 8'd63 :
                               turned ? 8'd134 : 8'd95);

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

wire [GROUP:1] move;    // Phase 1 to GROUP

wire [ 4:0] row_in;     // New bit 63 of each row
wire [63:0] x[0:4];     // The rows as they were before the shift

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

            // Phases. The S-box moves all rows, everything else only one
            .copy   (copy),
            .move   (move & {GROUP{sbox || row == i}}),

            // New bit
            .d      (row_in[i]),

            // Old bits
            .old    (x[i])
        );
    end
endgenerate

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
reg [2:0] taps;

always @* begin
    case (row)
        3'd0:    taps = {x[0][0], x[0][19], x[0][28]};
        3'd1:    taps = {x[1][0], x[1][22], x[1][25]};
        3'd2:    taps = {x[2][0], x[2][1],  x[2][6]};
        3'd3:    taps = {x[3][0], x[3][10], x[3][17]};
        default: taps = {x[4][2], x[4][25], x[4][32]};
    endcase
end

// Delay line. It moves with every shift, which also lets words clear it
/* verilator lint_off UNUSEDSIGNAL */  // Only the oldest bit leaves the line
wire [31:0] line;
/* verilator lint_on UNUSEDSIGNAL */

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
    .d      (^taps),

    // The same bit, 32 shifts later
    .old    (line)
);

// Bit 0 of the chosen row
reg first;

always @* begin
    case (row)
        3'd0:    first = x[0][0];
        3'd1:    first = x[1][0];
        3'd2:    first = x[2][0];
        3'd3:    first = x[3][0];
        default: first = x[4][0];
    endcase
end

// The one XOR for data, key, keystream and tag
assign m_word_mixed = first ^ s_word_bit;

// Shifts 32 to 95 take the delay line, all others of a permutation turn the row
wire from_line = shift_reg[6] ^ shift_reg[5];
wire perm_bit  = from_line ? line[0] : first;
wire word_bit  = s_word_load ? s_word_bit : m_word_mixed;
wire new_bit   = busy_reg ? perm_bit : word_bit;

assign row_in = sbox ? {b4, b3 ^ b2, ~b2, b1 ^ b0, b0 ^ b4} : {5{new_bit}};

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
                pass_reg <= sbox ? 3'd0 : pass_reg + 3'd1;
            end

            // Row 4 ends the round
            if (pass_end && pass_reg == 3'd4) begin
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
