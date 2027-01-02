/*
 * Copyright 2026 msaare123
 * SPDX-License-Identifier: Apache-2.0
 */

// Ports of the library cells used in macro/, for lint and netlist checks only.
/* verilator lint_off DECLFILENAME */
/* verilator lint_off UNUSEDSIGNAL */
/* verilator lint_off UNDRIVEN */
(* blackbox *) module sg13cmos5l_inv_1 (output Y, input A); endmodule
(* blackbox *) module sg13cmos5l_inv_4 (output Y, input A); endmodule
(* blackbox *) module sg13cmos5l_nand2_1 (output Y, input A, input B); endmodule
(* blackbox *) module sg13cmos5l_nand2_2 (output Y, input A, input B); endmodule
(* blackbox *) module sg13cmos5l_nand3_1 (output Y, input A, input B, input C); endmodule
(* blackbox *) module sg13cmos5l_dfrbpq_1 (output Q, input CLK, input D, input RESET_B); endmodule
(* blackbox *) module sg13cmos5l_buf_1 (output X, input A); endmodule
(* blackbox *) module sg13cmos5l_fill_1 (); endmodule
(* blackbox *) module sg13cmos5l_fill_2 (); endmodule
(* blackbox *) module sg13cmos5l_fill_4 (); endmodule
(* blackbox *) module sg13cmos5l_fill_8 (); endmodule
(* blackbox *) module sg13cmos5l_decap_4 (); endmodule
(* blackbox *) module sg13cmos5l_decap_8 (); endmodule
(* blackbox *) module SB_LUT4 (output O, input I0, input I1, input I2, input I3); parameter [15:0] LUT_INIT = 16'd0; endmodule
(* blackbox *) module SB_DFFR (output Q, input C, input D, input R); endmodule
(* blackbox *) module SB_DFFNR (output Q, input C, input D, input R); endmodule
(* blackbox *) module SB_GB (output GLOBAL_BUFFER_OUTPUT, input USER_SIGNAL_TO_GLOBAL_BUFFER); endmodule
