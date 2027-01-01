/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*!
 * @title Registers and control
 * Registers and control of the crypto device, between the byte streams of
 * [i2c_slave] and [pd_ascon].
 *
 *   written   the first byte of a transfer is the pointer, the rest are data
 *   pointer   two bits, and it stays where it is
 *   byte_reg  the only data register. It takes a byte from the host or eight
 *             random bits and feeds them to the core, or it collects eight
 *             bits from the core for the host
 *
 * Random bits make the key, the nonce and the stream. The nonce goes on to the
 * host, bits for a key never do: the core sends them only to a slot.
 *
 * The stream is a KEY for the host instead of a slot, with longer blocks. Each
 * block is an XOF of its own, and the next one starts until a stop comes. The
 * slots stand still.
 *
 * Two slots, each empty or with a key of one type. A data key is only for ENC
 * and DEC, a parent key only for DERIVE into the other slot. A parent key must
 * be erased with ZERO before its slot can be filled again.
 *
 * IRQ is low as long as the chip waits for the host: a byte can go in or out,
 * or the operation has ended. The start command asks for it. A read of STATUS
 * after the end lets it go. It pauses during a transfer to this device.
 *
 * Whatever does not fit the running operation stops it, and the core erases
 * itself: data at the wrong time, too early a read, another start. So does an
 * alarm while random bits are in use. The host sees that STATUS is idle.
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module pd_ctrl (
    input  wire       clk,
    input  wire       rst_n,

    //! Transfer in progress, a level from [i2c_slave]
    input  wire       active,

    //! Written bytes AXIS input. Always taken, so no tready
    input  wire [7:0] s_wr_axis_tdata,
    input  wire       s_wr_axis_tvalid,

    //! Bytes to send AXIS output. Always the present value of the register
    output wire [7:0] m_rd_axis_tdata,
    output wire       m_rd_axis_tvalid,
    input  wire       m_rd_axis_tready,

    //! Random bits AXIS input, 1 bit per beat
    input  wire       s_rand_axis_tdata,
    input  wire       s_rand_axis_tvalid,
    output wire       s_rand_axis_tready,
    input  wire       alarm,            //! Level: too few healthy racers

    //! IRQ pin, open drain: 1 pulls it low
    output wire       irq_low,

    //! Start and stop of [pd_ascon]
    output wire [1:0] m_cmd_op,
    output wire       m_cmd_valid,
    input  wire       m_cmd_ready,      //! Also its idle flag
    output wire       m_xof_out,        //! Level: the XOF is for the host
    output wire       m_stop_valid,
    input  wire       m_stop_ready,

    //! Data bits to [pd_ascon]
    output wire       m_data_bit,
    output wire       m_data_end,
    output wire       m_data_look,
    output wire       m_data_key,       //! The bits come from the slot
    output wire       m_data_valid,
    input  wire       m_data_ready,

    //! Text, keystream or tag from [pd_ascon]
    input  wire       s_data_bit,
    input  wire       s_data_valid,
    output wire       s_data_ready,

    //! Slot in use, a level
    output wire       slot,

    //! State of [pd_ascon], see there
    input  wire [1:0] op,
    input  wire       need_data,
    input  wire       in_part,
    input  wire       can_look,
    input  wire       filling,
    input  wire       busy,
    input  wire       turn,
    input  wire       tag_ok
);

localparam [1:0]
    REG_CMD    = 2'd0,
    REG_STATUS = 2'd1,
    REG_DATA   = 2'd2,
    REG_ID     = 2'd3;

// Commands. Bit 2 marks a start, and the lowest two are then the operation of
// the core. ZERO is a fill as well, and DERIVE an XOF. Bit 3 is the slot, and
// bit 4 the type of a new key: 1 = parent. Bit 5 of a start asks for the IRQ,
// and bit 6 turns KEY into the stream
localparam [2:0]
    CMD_ZERO   = 3'd1,
    CMD_END    = 3'd2,
    CMD_DERIVE = 3'd3,
    CMD_KEY    = 3'd4;

localparam [1:0]
    OP_XOF  = 2'd0,
    OP_FILL = 2'd1,
    OP_ENC  = 2'd2;

localparam [1:0]
    BYTE_FREE = 2'd0,       // Empty, or collects bits
    BYTE_FEED = 2'd1,       // Bits go to the core
    BYTE_HOST = 2'd2;       // A byte for the host

// Turns of the core for a new key: the start, eight blocks of 64 random bits,
// the padding, and two of output. DERIVE begins later: the start, one block
// with the type in every bit, two from the parent slot, and one for the id. A
// block of the stream has two more of random bits, before turn 0, and two more
// of output
localparam [4:0]
    TURN_KEY         = 5'd0,
    TURN_DERIVE      = 5'd4,
    TURN_ID          = 5'd8,
    TURN_END         = 5'd9,
    TURN_DONE        = 5'd12,
    TURN_STREAM_DONE = 5'd14,
    TURN_STREAM      = 5'd30;

reg [1:0]   ptr_reg;
reg         first_reg;      //! The next written byte is the pointer
reg [7:0]   byte_reg;
reg [2:0]   cnt_reg;        //! Bits of byte_reg fed or collected so far
reg [1:0]   state_reg;
reg [4:0]   turn_reg;
reg         end_reg;        //! An end beat waits
reg         stop_reg;       //! A stop waits
reg         other_reg;      //! The fill is ZERO, or the XOF is DERIVE
reg         stream_reg;     //! The XOF is for the host, block after block
reg         slot_reg;       //! Slot of the operation, the new one in DERIVE
reg [1:0]   full_reg;       //! The slot holds a key
reg [1:0]   parent_reg;     //! The key is, or will be, a parent
reg         refused_reg;    //! The last start was not allowed
reg         irq_en_reg;     //! The operation uses the IRQ
reg         irq_reg;

// Between two blocks of the stream only the core is idle
wire idle = m_cmd_ready && !stream_reg;
wire next = m_cmd_ready && stream_reg;
wire xof  = op == OP_XOF;

// Random bits are used now. The other data come from the host, or are zeros
wire derive = xof && other_reg;
wire nonce  = op == OP_ENC && need_data && !in_part;
wire random = nonce || (xof && !other_reg);
wire zeros  = op == OP_FILL && other_reg;

// The first blocks of DERIVE: the type, then the parent key
wire given     = derive && !turn_reg[3];
wire from_slot = given && (&turn_reg[2:1]);
wire key_end   = xof && turn_reg == TURN_END;

// A byte may be written. In a block of text the keystream comes first
wire can_write = need_data && !random && !zeros && !busy && !end_reg &&
                 !stop_reg && (!derive || turn_reg == TURN_ID) &&
                 state_reg == (can_look ? BYTE_HOST : BYTE_FREE);
wire can_read = state_reg == BYTE_HOST;

/* ****************************************************************************
 * Registers
 * ************************************************************************* */
wire data_byte = s_wr_axis_tvalid && !first_reg;
wire wr_cmd    = data_byte && ptr_reg == REG_CMD;
wire wr_data   = data_byte && ptr_reg == REG_DATA;
wire rd_data   = m_rd_axis_tready && ptr_reg == REG_DATA;

wire [2:0] cmd = s_wr_axis_tdata[2:0];

// Slot of the command, and the other one, which is the parent in DERIVE
wire        new_slot  = s_wr_axis_tdata[3];
wire        stream    = s_wr_axis_tdata[6];
wire [1:0]  is_parent = full_reg & parent_reg;
wire [1:0]  is_data   = full_reg & ~parent_reg;

reg allowed;

always @* begin
    case (cmd)
        CMD_ZERO:   allowed = 1'b1;
        CMD_DERIVE: allowed = is_parent[!new_slot] && !is_parent[new_slot];
        default:    allowed = cmd[1] ? is_data[new_slot] : !is_parent[new_slot];
    endcase
    if (stream) allowed = cmd == CMD_KEY;
end

// An operation that is not allowed does not start, and STATUS stays idle. The
// tag result of the operation before is then not shown any more
wire cmd_start = wr_cmd && (cmd[2] || cmd[0]);
wire cmd_end   = wr_cmd && cmd == CMD_END && can_write && in_part && !xof;
wire start     = cmd_start && idle && allowed;

wire misuse = (wr_cmd && !cmd_end) || (wr_data && !can_write) ||
              (rd_data && !can_read) || (random && alarm);

reg [7:0] value;

always @* begin
    case (ptr_reg)
        REG_STATUS: value = {is_parent, full_reg, can_write, can_read,
                             tag_ok && !refused_reg, !idle};
        REG_DATA: value = can_read ? byte_reg : 8'd0;
        REG_ID:   value = 8'hE8;
        default:  value = 8'd0;
    endcase
end

assign m_rd_axis_tdata  = value;
assign m_rd_axis_tvalid = 1'b1;

/* ****************************************************************************
 * Bits to and from the core
 * ************************************************************************* */
wire key_done = xof && turn_reg == (stream_reg ? TURN_STREAM_DONE : TURN_DONE);
wire feed     = state_reg == BYTE_FEED;

wire collect_rand = s_rand_axis_tready && s_rand_axis_tvalid;
wire collect_core = s_data_valid && state_reg == BYTE_FREE;
wire fed          = m_data_ready && feed;

// Only the nonce stays in the register while it is fed
wire bit_in = collect_rand ? s_rand_axis_tdata :
              collect_core ? s_data_bit : byte_reg[0] && nonce;

always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
        ptr_reg     <= REG_CMD;
        first_reg   <= 1'b1;
        byte_reg    <= 8'd0;
        cnt_reg     <= 3'd0;
        state_reg   <= BYTE_FREE;
        turn_reg    <= TURN_KEY;
        end_reg     <= 1'b0;
        stop_reg    <= 1'b0;
        other_reg   <= 1'b0;
        stream_reg  <= 1'b0;
        slot_reg    <= 1'b0;
        full_reg    <= 2'b00;
        parent_reg  <= 2'b00;
        refused_reg <= 1'b0;
        irq_en_reg  <= 1'b0;
        irq_reg     <= 1'b0;
    end else begin
        // A start that is refused must not leave the host waiting
        irq_reg <= irq_en_reg && !active && (can_read || can_write || idle);
        if (cmd_start && idle) begin
            irq_en_reg  <= s_wr_axis_tdata[5];
            refused_reg <= !allowed;
        end else if (m_rd_axis_tready && ptr_reg == REG_STATUS && idle) begin
            irq_en_reg <= 1'b0;
        end

        // A written byte is taken at once, so none waits after a transfer
        if (!active) first_reg <= 1'b1;
        if (s_wr_axis_tvalid && first_reg) begin
            first_reg <= 1'b0;
            ptr_reg   <= s_wr_axis_tdata[1:0];
        end

        if (collect_rand || collect_core || fed) begin
            byte_reg <= {bit_in, byte_reg[7:1]};
            cnt_reg <= cnt_reg + 3'd1;
            if (&cnt_reg) begin
                state_reg <= collect_rand ? BYTE_FEED :
                             collect_core || nonce ? BYTE_HOST :
                             BYTE_FREE;
            end
        end

        if (rd_data && can_read) state_reg <= BYTE_FREE;

        if (wr_data && can_write) begin
            state_reg <= BYTE_FEED;
            byte_reg  <= s_wr_axis_tdata;
        end

        if (cmd_end) begin
            state_reg <= BYTE_FREE;
            end_reg   <= 1'b1;
        end else if (m_data_ready) begin
            end_reg <= 1'b0;
        end

        if (turn) begin
            turn_reg <= turn_reg + 5'd1;
            if (filling && !xof) full_reg[slot_reg] <= !other_reg;
        end

        if (misuse && !idle) stop_reg <= 1'b1;

        if (m_stop_valid && m_stop_ready) begin
            stop_reg <= 1'b0;
            end_reg  <= 1'b0;
            cnt_reg  <= 3'd0;
            turn_reg <= TURN_KEY;
            if (stop_reg || misuse || !stream_reg) begin
                stream_reg <= 1'b0;
                state_reg  <= BYTE_FREE;
                byte_reg   <= 8'd0;
            end
            if (key_done && !stop_reg && !misuse && !stream_reg) begin
                full_reg[slot_reg] <= 1'b1;
            end
        end

        // The last byte of a block may still wait for the host
        if (next) turn_reg <= TURN_STREAM;

        if (start) begin
            state_reg <= BYTE_FREE;
            turn_reg   <= cmd == CMD_DERIVE ? TURN_DERIVE :
                          stream ? TURN_STREAM : TURN_KEY;
            other_reg  <= !cmd[2];
            stream_reg <= stream;
            slot_reg   <= new_slot;
            if (!stream && !(cmd[2] && cmd[1])) begin   // The slot changes
                full_reg[new_slot]   <= 1'b0;
                parent_reg[new_slot] <= s_wr_axis_tdata[4] && cmd != CMD_ZERO;
            end
        end
    end
end

assign irq_low = irq_reg;

assign m_cmd_op     = next || cmd == CMD_DERIVE ? OP_XOF : cmd[1:0];
assign m_cmd_valid  = start || next;
assign m_xof_out    = stream_reg;
assign m_stop_valid = stop_reg || key_done;

assign m_data_bit   = given ? parent_reg[slot_reg] : feed && byte_reg[0];
assign m_data_end   = end_reg || key_end;
assign m_data_look  = can_look && state_reg == BYTE_FREE && !end_reg;
assign m_data_valid = feed || m_data_end || m_data_look || zeros || given;
assign m_data_key   = from_slot;

assign slot         = slot_reg ^ from_slot;
assign s_data_ready = !can_read;

assign s_rand_axis_tready = random && need_data && !m_data_end &&
                            state_reg == BYTE_FREE;

endmodule

`resetall
