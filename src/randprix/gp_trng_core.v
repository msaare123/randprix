/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

/*!
 * @title Random number generator
 * The random number generator without its I2C slave and pins.
 *
 *   gp_racer_ch x N_RACERS --> gp_sampler --> output -------> gp_i2c_regs
 *         ^            |--> gp_lap_timer -----------------------> |
 *         |            |--> gp_stats                              |
 *         |            |      | gp_limits                         |
 *         |            \--> gp_health_gate --- flags -----------> |
 *         |                      | gp_combiner --> output ------> |
 *         +------------------- settings, trim --------------------+
 *         \--- gp_tuner <--- gp_cal_ctrl <------ requests --------/
 *
 *   output   gp_shift_reg, then gp_byte_fifo
 *
 *   IDLE     all rings stopped, except during a calibration
 *   RUN      enabled racers race, and the XOR of all usable ones is sent
 *   RAW      the same, but laps[1] of the selected racer is sent
 *   LAP      the same, but whole results of the selected racer are sent
 *
 * A calibration works in every mode. In RAW and LAP it goes on only as fast as
 * the host reads, if it uses the selected racer.
 *
 * A racer that passes its calibration is tested bit by bit. When its gate is
 * open it is usable, and [gp_stats] checks its spread in turn with the others.
 *
 * For a racer in manual mode the host sets the trim. It measures the racer by
 * itself, from the results that LAP sends.
 */

// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

module gp_trng_core #(
    parameter N_RACERS   = 3,       //! 1 to 4
    parameter MIN_USABLE = 3'd1     //! 1 to N_RACERS
)(
    input  wire                clk,
    input  wire                rst_n,

    //! Control, a level: 1 stops all rings. Synchronous to clk
    input  wire                inhibit,

    //! Transfer in progress, a level from [i2c_slave]
    input  wire                active,

    //! Written bytes AXIS input
    input  wire [         7:0] s_wr_axis_tdata,
    input  wire                s_wr_axis_tvalid,
    output wire                s_wr_axis_tready,

    //! Bytes to send AXIS output
    output wire [         7:0] m_rd_axis_tdata,
    output wire                m_rd_axis_tvalid,
    input  wire                m_rd_axis_tready,

    //! Status, levels
    output wire                ready,           //! A random byte can be read
    output wire                alarm,           //! Too few healthy racers
    output wire                irq_low,         //! 1 pulls the IRQ pin low

    //! Debug, all 0 unless in RAW or LAP
    output wire                raw_bit,         //! Newest bit sent
    output wire                raw_valid,       //! 1 for one clock per bit
    output wire [N_RACERS-1:0] mon              //! Lap clock / 256, not on clk
);

localparam [1:0]    MODE_IDLE = 2'd0;
localparam [1:0]    MODE_RUN  = 2'd1;
localparam [1:0]    MODE_RAW  = 2'd2;
localparam [1:0]    MODE_LAP  = 2'd3;
localparam [2:0]    RACERS    = N_RACERS;

generate
if (N_RACERS < 1 || N_RACERS > 4 || MIN_USABLE < 3'd1
        || {29'd0, MIN_USABLE} > N_RACERS) begin : g_check
    // No such module: stops the build
    invalid_parameters
    invalid_parameters_inst ();
end
endgenerate

wire [         1:0] mode;
wire [         1:0] racer_sel;
wire [N_RACERS-1:0] enable;
wire [         7:0] tmax;
wire [         1:0] min_laps;
wire [N_RACERS-1:0] manual;
wire                auto_cal;
wire                trim_dir;
wire                lock;

reg [1:0]   mode_last_reg;          //! Settings one clock ago, to see changes
reg [1:0]   sel_last_reg;
reg         raw_bit_reg;
reg         raw_valid_reg;
reg         meas_for_tuner_reg;     //! 0 = it is a spread check
reg [1:0]   check_racer_reg;        //! Racer of the next spread check

wire [         1:0] tuned_racer;
wire [N_RACERS-1:0] cal_pending;    //! Racers that are not finished yet

wire sampling = mode == MODE_RAW || mode == MODE_LAP;
// A calibration runs the rings in IDLE too
wire                cal_runs = |(cal_pending & enable & ~manual);
wire                racing   = (mode != MODE_IDLE || cal_runs) && !inhibit;
wire [N_RACERS-1:0] run      = racing ? enable : {N_RACERS{1'b0}};

/*! ***************************************************************************
 * gp_racer_ch: the racers, one channel each
 * ************************************************************************* */
wire [ N_RACERS*4-1:0]  trim_coarse;
wire [ N_RACERS*4-1:0]  trim_medium;
wire [N_RACERS*16-1:0]  trim_choice;
wire [   N_RACERS-1:0]  new_ready;

// New trim code from the host, only for racers in manual mode
wire signed [         3:0]  host_coarse;
wire signed [         3:0]  host_medium;
wire        [        15:0]  host_choice;
wire        [N_RACERS-1:0]  host_valid;

// New trim code from the tuner, never for one of those
wire signed [         3:0]  tune_coarse;
wire signed [         3:0]  tune_medium;
wire        [        15:0]  tune_choice;
wire                        tune_valid;
reg        [N_RACERS-1:0]   tuned_hot;
wire        [   N_RACERS-1:0]   tune_hot = tune_valid ? tuned_hot
                                                      : {N_RACERS{1'b0}};
wire [N_RACERS-1:0] new_valid = host_valid | tune_hot;

wire [N_RACERS*14-1:0]  race_laps;
wire [   N_RACERS-1:0]  race_winner;
wire [   N_RACERS-1:0]  race_timeout;
wire [   N_RACERS-1:0]  race_valid;
wire [   N_RACERS-1:0]  race_ready;
wire [   N_RACERS-1:0]  lap_clk;
wire [   N_RACERS-1:0]  in_race;
wire [   N_RACERS-1:0]  lap_512;

genvar g;

generate
for (g = 0; g < N_RACERS; g = g + 1) begin : g_racer
    wire signed [ 3:0]  new_coarse = manual[g] ? host_coarse : tune_coarse;
    wire signed [ 3:0]  new_medium = manual[g] ? host_medium : tune_medium;
    wire        [15:0]  new_choice = manual[g] ? host_choice : tune_choice;

    gp_racer_ch
    racer_ch_inst (
        .clk            (clk),
        .rst_n          (rst_n),

        // Settings
        .run            (run[g]),
        .tmax           (tmax),

        // New trim code
        .s_coarse       (new_coarse),
        .s_medium       (new_medium),
        .s_choice       (new_choice),
        .s_valid        (new_valid[g]),
        .s_ready        (new_ready[g]),

        // Trim code in use
        .trim_coarse    (trim_coarse[4*g+:4]),
        .trim_medium    (trim_medium[4*g+:4]),
        .trim_choice    (trim_choice[16*g+:16]),

        // Result
        .m_laps         (race_laps[14*g+:14]),
        .m_winner       (race_winner[g]),
        .m_timeout      (race_timeout[g]),
        .m_valid        (race_valid[g]),
        .m_ready        (race_ready[g]),

        // For the lap timer
        .racing         (in_race[g]),
        .lap_512        (lap_512[g]),

        // Debug
        .mon            (lap_clk[g])
    );
end
endgenerate

assign mon = sampling ? lap_clk : {N_RACERS{1'b0}};

/*! ***************************************************************************
 * gp_sampler: bits of the selected racer. All other results are dropped, and so
 * are those from before a trim change, or the channel could not take the trim
 * ************************************************************************* */
wire sel_changed = racer_sel != sel_last_reg;
wire changed     = mode != mode_last_reg || (sampling && sel_changed);

reg [        13:0]  sel_laps;
reg                 sel_winner;
reg                 sel_timeout;
reg                 sel_valid;
reg                 sel_new_trim;
reg                 sel_racing;
reg                 sel_lap_512;
wire                sel_take;
reg [N_RACERS-1:0]  sampler_ready;      //! Or not the selected racer

wire restart = changed || (sampling && sel_new_trim);

// The racer that gp_stats listens to
wire [         1:0] meas_racer;
reg [        13:0]  meas_laps;
reg                 meas_winner;
reg                 meas_timeout;
reg                 meas_valid;
wire                meas_ready;
reg [N_RACERS-1:0]  meas_hot;
reg [N_RACERS-1:0]  stats_ready;    //! Or not the measured racer

wire [N_RACERS-1:0] gate_race_ready;

// Racers to check
wire [N_RACERS-1:0] usable;         //! Gate open and racer enabled
reg                 check_usable;
reg                 meas_check;     //! The measured racer may be checked

// Enabled racers that have not failed
wire [N_RACERS-1:0] healthy;
reg [         2:0]  n_healthy;

wire bit_data;
wire bit_valid;
integer     i;

// Trim code in use by the racer that is calibrated
reg [ 3:0]  tuned_coarse;
reg [ 3:0]  tuned_medium;
reg [15:0]  tuned_choice;

always @* begin
    sel_laps      = 14'd0;
    sel_winner    = 1'b0;
    sel_timeout   = 1'b0;
    sel_valid     = 1'b0;
    sampler_ready = {N_RACERS{1'b1}};
    sel_new_trim  = 1'b0;
    sel_racing    = 1'b0;
    sel_lap_512   = 1'b0;

    tuned_hot    = {N_RACERS{1'b0}};
    tuned_coarse = 4'd0;
    tuned_medium = 4'd0;
    tuned_choice = 16'd0;

    meas_laps    = 14'd0;
    meas_winner  = 1'b0;
    meas_timeout = 1'b0;
    meas_valid   = 1'b0;
    meas_check   = 1'b0;
    meas_hot     = {N_RACERS{1'b0}};
    stats_ready  = {N_RACERS{1'b1}};
    check_usable = 1'b0;
    n_healthy    = 3'd0;
    for (i = 0; i < N_RACERS; i = i + 1) begin
        if (racer_sel == i[1:0]) begin
            sel_laps    = race_laps[14*i+:14];
            sel_winner  = race_winner[i];
            sel_timeout = race_timeout[i];
            sel_valid   = race_valid[i] && gate_race_ready[i]
                          && (meas_racer != i[1:0] || meas_ready);
            sampler_ready[i] = sel_take;
            sel_new_trim     = new_valid[i];
            sel_racing       = in_race[i];
            sel_lap_512      = lap_512[i];
        end
        if (tuned_racer == i[1:0]) begin
            tuned_hot[i] = 1'b1;
            tuned_coarse = trim_coarse[4*i+:4];
            tuned_medium = trim_medium[4*i+:4];
            tuned_choice = trim_choice[16*i+:16];
        end
        if (meas_racer == i[1:0]) begin
            meas_laps    = race_laps[14*i+:14];
            meas_winner  = race_winner[i];
            meas_timeout = race_timeout[i];
            meas_valid     = race_valid[i] && sampler_ready[i]
                             && gate_race_ready[i];
            meas_check     = usable[i];
            meas_hot[i]    = 1'b1;
            stats_ready[i] = meas_ready;
        end
        n_healthy = n_healthy + {2'd0, healthy[i] && enable[i]};
        if (check_racer_reg == i[1:0]) check_usable = usable[i];
    end
end

// A result is taken when all of its receivers can take it, and each one is
// only offered what the others can take
assign race_ready = sampler_ready & stats_ready & gate_race_ready;

assign alarm = n_healthy < MIN_USABLE;

wire [7:0]  byte_data;
wire        byte_valid;
wire        byte_ready;

gp_sampler
sampler_inst (
    .clk            (clk),
    .rst_n          (rst_n),

    // Control
    .clear          (restart || !sampling),
    .sel_lap        (mode == MODE_LAP),
    .hold           (byte_valid),

    // Race result
    .s_laps         (sel_laps),
    .s_winner       (sel_winner),
    .s_timeout      (sel_timeout),
    .s_valid        (sel_valid),
    .s_ready        (sel_take),

    // Random bits
    .m_axis_tdata   (bit_data),
    .m_axis_tvalid  (bit_valid)
);

/*! ***************************************************************************
 * gp_lap_timer: lap time of the selected racer
 * ************************************************************************* */
wire [7:0] lap_time;

gp_lap_timer
lap_timer_inst (
    .clk            (clk),
    .rst_n          (rst_n),

    // Control
    .clear          (sel_changed),

    // Selected racer
    .start          (sel_racing),
    .mark_async     (sel_lap_512),

    // Result
    .clocks         (lap_time)
);

/*! ***************************************************************************
 * gp_shift_reg: the 8 newest bits
 * ************************************************************************* */
wire mix_data;
wire mix_valid;
wire output_fail;       //! The combined bits have failed their test
wire empty       = restart || output_fail || (mode == MODE_RUN && alarm);

// From the combiner, or straight from one racer
wire new_bit       = sampling ? bit_data : mix_data;
wire new_bit_valid = sampling ? bit_valid : mix_valid;

gp_shift_reg
shift_reg_inst (
    .clk            (clk),
    .rst_n          (rst_n),

    // Control
    .clear          (empty),

    // Random bits
    .s_axis_tdata   (new_bit),
    .s_axis_tvalid  (new_bit_valid),

    // Random byte
    .m_axis_tdata   (byte_data),
    .m_axis_tvalid  (byte_valid),
    .m_axis_tready  (byte_ready)
);

/*! ***************************************************************************
 * gp_byte_fifo: bytes that wait for I2C
 * ************************************************************************* */
wire [7:0]  rand_data;
wire        rand_ready;
wire [4:0]  level;

gp_byte_fifo
byte_fifo_inst (
    .clk            (clk),
    .rst_n          (rst_n),

    // Control
    .clear          (empty),

    // From the shift register
    .s_axis_tdata   (byte_data),
    .s_axis_tvalid  (byte_valid),
    .s_axis_tready  (byte_ready),

    // Random byte
    .m_axis_tdata   (rand_data),
    .m_axis_tvalid  (ready),
    .m_axis_tready  (rand_ready),

    // Bytes in it
    .level          (level)
);

/*! ***************************************************************************
 * gp_stats: measurements for the tuner, and between them the spread check of
 * each usable racer in turn. The tuner goes first, so its request drops a check
 * ************************************************************************* */
wire        meas_req_ready;
wire [14:0] meas_res_acc;
wire [19:0] meas_res_sum;
wire        meas_res_winner;
wire [ 4:0] meas_res_tmo;
wire        meas_res_valid;
wire        meas_res_ready;

// A result for the tuner waits for the racer to take a new trim
wire meas_req_valid;
wire tuner_res_ready;
wire search_cancel;

wire no_check = !meas_check || meas_req_valid;

wire check_result = meas_res_valid && !meas_for_tuner_reg;

wire meas_cancel = meas_for_tuner_reg ? search_cancel : no_check;

// The next measurement. A check skips fewer races, because its trim is not new
wire [1:0]  next_racer = meas_req_valid ? tuned_racer : check_racer_reg;
wire [2:0]  next_skip  = meas_req_valid ? 3'd4 : 3'd1;
wire        next_valid = meas_req_valid || check_usable;

gp_stats
stats_inst (
    .clk            (clk),
    .rst_n          (rst_n),

    // Control
    .cancel         (meas_cancel),

    // Request
    .s_racer        (next_racer),
    .s_skip         (next_skip),
    .s_stop_early   (meas_req_valid),
    .s_valid        (next_valid),
    .s_ready        (meas_req_ready),

    // Race result
    .s_race_laps    (meas_laps),
    .s_race_winner  (meas_winner),
    .s_race_timeout (meas_timeout),
    .s_race_valid   (meas_valid),
    .s_race_ready   (meas_ready),

    // Racer of the present measurement
    .m_racer        (meas_racer),

    // Result
    .m_acc          (meas_res_acc),
    .m_sum          (meas_res_sum),
    .m_winner       (meas_res_winner),
    .m_tmo          (meas_res_tmo),
    .m_valid        (meas_res_valid),
    .m_ready        (meas_res_ready)
);

assign meas_res_ready = !meas_for_tuner_reg || tuner_res_ready;

/*! ***************************************************************************
 * gp_limits: the verdict on that result
 * ************************************************************************* */
wire meas_res_accept;
wire meas_res_warning;
wire meas_res_fail;

gp_limits
limits_inst (
    // Setting
    .min_laps   (min_laps),

    // Measurement
    .acc        (meas_res_acc),
    .sum        (meas_res_sum),
    .tmo        (meas_res_tmo),

    // Verdict
    .accept     (meas_res_accept),
    .warning    (meas_res_warning),
    .fail       (meas_res_fail)
);

/*! ***************************************************************************
 * gp_tuner: searches a trim for one racer
 * ************************************************************************* */
wire search_req_full;
wire search_req_valid;
wire search_req_ready;
wire search_res_pass;
wire search_res_valid;

wire tune_ready      = |(new_ready & tuned_hot);
wire tuner_res_valid = meas_res_valid && meas_for_tuner_reg;

gp_tuner
tuner_inst (
    .clk            (clk),
    .rst_n          (rst_n),

    // Control
    .cancel         (search_cancel),
    .trim_dir       (trim_dir),

    // Search request
    .s_full         (search_req_full),
    .s_valid        (search_req_valid),
    .s_ready        (search_req_ready),

    // Trim code in use
    .trim_coarse    (tuned_coarse),
    .trim_medium    (tuned_medium),
    .trim_choice    (tuned_choice),

    // New trim code
    .m_trim_coarse  (tune_coarse),
    .m_trim_medium  (tune_medium),
    .m_trim_choice  (tune_choice),
    .m_trim_valid   (tune_valid),
    .m_trim_ready   (tune_ready),

    // Measurement request
    .m_meas_valid   (meas_req_valid),
    .m_meas_ready   (meas_req_ready),

    // Result
    .s_res_accept   (meas_res_accept),
    .s_res_sum      (meas_res_sum),
    .s_res_winner   (meas_res_winner),
    .s_res_tmo      (meas_res_tmo),
    .s_res_valid    (tuner_res_valid),
    .s_res_ready    (tuner_res_ready),

    // Verdict
    .m_pass         (search_res_pass),
    .m_valid        (search_res_valid)
);

/*! ***************************************************************************
 * gp_cal_ctrl: which racer is calibrated, and when
 * ************************************************************************* */
wire [  N_RACERS-1:0]   open;
wire [2*N_RACERS-1:0]   gate_state;
wire [  N_RACERS-1:0]   health_fail;
wire [  N_RACERS-1:0]   tune_fail;
wire [  N_RACERS-1:0]   spread_warning;
wire [  N_RACERS-1:0]   spread_fail;
wire [  N_RACERS-1:0]   gate_close;
wire [  N_RACERS-1:0]   cal_req_racers;
wire                    cal_req_full;
wire                    cal_req_valid;
wire                    cal_res_pass;
wire                    cal_res_valid;

gp_cal_ctrl #(
    .N_RACERS           (N_RACERS)
) cal_ctrl_inst (
    .clk                (clk),
    .rst_n              (rst_n),

    // Settings
    .auto_cal           (auto_cal),
    .lock               (lock),
    .inhibit            (inhibit),
    .enable             (enable),
    .manual             (manual),

    // State of each racer
    .gate_state         (gate_state),

    // Calibration request
    .s_racers           (cal_req_racers),
    .s_full             (cal_req_full),
    .s_valid            (cal_req_valid),

    // Search request
    .m_full             (search_req_full),
    .m_valid            (search_req_valid),
    .m_ready            (search_req_ready),

    // Verdict of the search
    .s_search_res_pass  (search_res_pass),
    .s_search_res_valid (search_res_valid),

    // Verdict of the calibration
    .m_cal_res_pass     (cal_res_pass),
    .m_cal_res_valid    (cal_res_valid),

    // Control
    .racer              (tuned_racer),
    .cancel             (search_cancel),
    .close              (gate_close),

    // Racers not finished yet
    .cal_pending        (cal_pending)
);

/*! ***************************************************************************
 * gp_health_gate: tests the bits of each racer. A calibration or a new trim
 * closes the gate, and only a calibration that passes opens it again. The trim
 * closes it while it waits, or a held result could keep it waiting for ever
 * ************************************************************************* */
wire [N_RACERS-1:0] gate_data;
wire [N_RACERS-1:0] gate_valid;
wire [N_RACERS-1:0] gate_ready;

generate
for (g = 0; g < N_RACERS; g = g + 1) begin : g_gate
    wire close        = host_valid[g] || gate_close[g];
    wire verdict_here = cal_res_valid && tuned_hot[g];
    wire check_here   = check_result && meas_hot[g];
    wire race_offered = race_valid[g] && sampler_ready[g] && stats_ready[g];

    gp_health_gate
    health_gate_inst (
        .clk                (clk),
        .rst_n              (rst_n),

        // Control
        .close              (close),
        .output_fail        (output_fail && enable[g]),

        // Verdict of a calibration
        .s_accept           (cal_res_pass),
        .s_accept_valid     (verdict_here),

        // Spread check
        .s_spread_warning   (meas_res_warning),
        .s_spread_fail      (meas_res_fail),
        .s_spread_valid     (check_here),

        // Race result
        .s_race_bit         (race_laps[14*g+1]),
        .s_race_timeout     (race_timeout[g]),
        .s_race_valid       (race_offered),
        .s_race_ready       (gate_race_ready[g]),

        // Random bits
        .m_axis_tdata       (gate_data[g]),
        .m_axis_tvalid      (gate_valid[g]),
        .m_axis_tready      (gate_ready[g]),

        // State and flags
        .state              (gate_state[2*g+:2]),
        .open               (open[g]),
        .healthy            (healthy[g]),
        .health_fail        (health_fail[g]),
        .tune_fail          (tune_fail[g]),
        .spread_warning     (spread_warning[g]),
        .spread_fail        (spread_fail[g])
    );
end
endgenerate

assign usable = open & enable;

/*! ***************************************************************************
 * gp_combiner: XOR of all usable racers. Outside RUN it drops every bit
 * ************************************************************************* */
wire [N_RACERS-1:0] mixed = mode == MODE_RUN ? usable : {N_RACERS{1'b0}};

gp_combiner #(
    .N_RACERS       (N_RACERS),
    .MIN_USABLE     (MIN_USABLE)
) combiner_inst (
    // Racers that take part
    .open           (mixed),

    // Bits of each racer
    .s_axis_tdata   (gate_data),
    .s_axis_tvalid  (gate_valid),
    .s_axis_tready  (gate_ready),

    // Random bits
    .m_axis_tdata   (mix_data),
    .m_axis_tvalid  (mix_valid)
);

/*! ***************************************************************************
 * gp_health_gate again: tests the combined bits, because racers that give equal
 * bits cancel each other. A failure fails all usable racers. Without a usable
 * racer it starts again, which also ends the failure
 * ************************************************************************* */
wire none_usable = ~|usable;

gp_health_gate
output_test_inst (
    .clk                (clk),
    .rst_n              (rst_n),

    // Control
    .close              (1'b0),
    .output_fail        (1'b0),

    // Start
    .s_accept           (1'b1),
    .s_accept_valid     (none_usable),

    // Spread check, not used
    .s_spread_warning   (1'b0),
    .s_spread_fail      (1'b0),
    .s_spread_valid     (1'b0),

    // Combined bits
    .s_race_bit         (mix_data),
    .s_race_timeout     (1'b0),
    .s_race_valid       (mix_valid),
    .s_race_ready       (),

    // Not a gate here
    .m_axis_tdata       (),
    .m_axis_tvalid      (),
    .m_axis_tready      (1'b1),

    // State and flags
    .state              (),
    .open               (),
    .healthy            (),
    .health_fail        (output_fail),
    .tune_fail          (),
    .spread_warning     (),
    .spread_fail        ()
);

/*! ***************************************************************************
 * gp_i2c_regs: the register map
 * ************************************************************************* */
gp_i2c_regs #(
    .N_RACERS           (N_RACERS),
    .MIN_USABLE         (MIN_USABLE)
) i2c_regs_inst (
    .clk                (clk),
    .rst_n              (rst_n),

    // Transfer in progress
    .active             (active),

    // Written bytes
    .s_wr_axis_tdata    (s_wr_axis_tdata),
    .s_wr_axis_tvalid   (s_wr_axis_tvalid),
    .s_wr_axis_tready   (s_wr_axis_tready),

    // Random byte
    .s_rand_axis_tdata  (rand_data),
    .s_rand_axis_tvalid (ready),
    .s_rand_axis_tready (rand_ready),

    // Flags of each racer
    .usable             (usable),
    .health_fail        (health_fail),
    .tune_fail          (tune_fail),
    .spread_warning     (spread_warning),
    .spread_fail        (spread_fail),
    .cal_pending        (cal_pending),

    // Flags
    .alarm              (alarm),

    // Only to be read
    .level              (level),
    .lap_time           (lap_time),

    // Trim codes in use
    .trim_coarse        (trim_coarse),
    .trim_medium        (trim_medium),
    .trim_choice        (trim_choice),

    // Bytes to send
    .m_rd_axis_tdata    (m_rd_axis_tdata),
    .m_rd_axis_tvalid   (m_rd_axis_tvalid),
    .m_rd_axis_tready   (m_rd_axis_tready),

    // Settings
    .mode               (mode),
    .racer_sel          (racer_sel),
    .auto_cal           (auto_cal),
    .trim_dir           (trim_dir),
    .enable             (enable),
    .tmax               (tmax),
    .min_laps           (min_laps),
    .manual             (manual),
    .lock               (lock),

    // IRQ pin
    .irq_low            (irq_low),

    // New trim code
    .m_trim_coarse      (host_coarse),
    .m_trim_medium      (host_medium),
    .m_trim_choice      (host_choice),
    .m_trim_valid       (host_valid),
    .m_trim_ready       (new_ready),

    // Calibration request
    .m_cal_racers       (cal_req_racers),
    .m_cal_full         (cal_req_full),
    .m_cal_valid        (cal_req_valid)
);

always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
        mode_last_reg      <= 2'd0;
        sel_last_reg       <= 2'd0;
        raw_bit_reg        <= 1'b0;
        raw_valid_reg      <= 1'b0;
        meas_for_tuner_reg <= 1'b0;
        check_racer_reg    <= 2'd0;
    end else begin
        mode_last_reg <= mode;
        sel_last_reg  <= racer_sel;
        raw_valid_reg <= sampling && bit_valid;
        if (!sampling) begin
            raw_bit_reg <= 1'b0;
        end else if (bit_valid) begin
            raw_bit_reg <= bit_data;
        end

        if (meas_req_ready) meas_for_tuner_reg <= meas_req_valid;

        // Goes round until a usable racer has its turn
        if (meas_req_ready && !meas_req_valid) begin
            check_racer_reg <= {1'b0, check_racer_reg} + 3'd1 == RACERS
                               ? 2'd0 : check_racer_reg + 2'd1;
        end
    end
end

assign raw_bit      = raw_bit_reg;
assign raw_valid    = raw_valid_reg;

endmodule

`resetall
