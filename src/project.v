/*
 * Copyright (c) 2025 bishamsingh
 * SPDX-License-Identifier: Apache-2.0
 *
 * Jane Street protocol-emulator top.
 * Loader + Shared Memory + Timing + Pin manager (LOAD/RUN mux).
 * See docs/DESIGN.md.
 */

`default_nettype none

module tt_um_bishamsingh_proto_emu (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);

  localparam integer DEPTH       = 512;
  localparam integer NUM_ENGINES = 4;
  localparam integer AW          = $clog2(DEPTH);

  // Default timing until image overlay (50 MHz / 115200 ≈ 434)
  localparam [15:0] DEFAULT_BIT_DIV = 16'd434;
  localparam [7:0]  DEFAULT_OS      = 8'd16;

  wire load_ack;
  wire run_ready;
  wire load_err;
  wire load_busy;

  wire       load_req;
  wire       load_done;
  wire       load_stb;
  wire [7:0] load_data;

  wire             mem_wr_en;
  wire [AW-1:0]   mem_wr_addr;
  wire [7:0]      mem_wr_data;
  wire [AW-1:0]   mem_rd_addr;
  wire [7:0]      mem_rd_data;

  wire bit_tick;
  wire baud16_tick;
  wire pin_err;

  // Engine PM unused until PR-6
  wire       eng_req = 1'b0;
  wire [3:0] eng_cmd = 4'd0;
  wire [3:0] eng_ch = 4'd0;
  wire [7:0] eng_wdata = 8'd0;
  wire [7:0] eng_rdata;
  wire       eng_done;
  wire       eng_err;

  shared_mem #(
      .DEPTH(DEPTH)
  ) u_mem (
      .clk     (clk),
      .rst_n   (rst_n),
      .wr_en   (mem_wr_en),
      .wr_addr (mem_wr_addr),
      .wr_data (mem_wr_data),
      .rd_addr (mem_rd_addr),
      .rd_data (mem_rd_data)
  );

  image_loader #(
      .DEPTH      (DEPTH),
      .NUM_ENGINES(NUM_ENGINES),
      .IMG_VERSION(8'd1)
  ) u_loader (
      .clk        (clk),
      .rst_n      (rst_n),
      .load_req   (load_req),
      .load_done  (load_done),
      .load_stb   (load_stb),
      .load_data  (load_data),
      .load_ack   (load_ack),
      .run_ready  (run_ready),
      .load_err   (load_err),
      .load_busy  (load_busy),
      .mem_wr_en  (mem_wr_en),
      .mem_wr_addr(mem_wr_addr),
      .mem_wr_data(mem_wr_data),
      .mem_rd_addr(mem_rd_addr),
      .mem_rd_data(mem_rd_data)
  );

  timing_unit u_timing (
      .clk         (clk),
      .rst_n       (rst_n),
      .enable      (run_ready),
      .bit_div     (DEFAULT_BIT_DIV),
      .oversample  (DEFAULT_OS),
      .bit_tick    (bit_tick),
      .baud16_tick (baud16_tick)
  );

  pin_manager u_pins (
      .clk         (clk),
      .rst_n       (rst_n),
      .ui_in       (ui_in),
      .uo_out      (uo_out),
      .uio_in      (uio_in),
      .uio_out     (uio_out),
      .uio_oe      (uio_oe),
      .load_ack    (load_ack),
      .run_ready   (run_ready),
      .load_err    (load_err),
      .load_busy   (load_busy),
      .load_req    (load_req),
      .load_done   (load_done),
      .load_stb    (load_stb),
      .load_data   (load_data),
      .bit_tick    (bit_tick),
      .baud16_tick (baud16_tick),
      .eng_req     (eng_req),
      .eng_cmd     (eng_cmd),
      .eng_ch      (eng_ch),
      .eng_wdata   (eng_wdata),
      .eng_rdata   (eng_rdata),
      .eng_done    (eng_done),
      .eng_err     (eng_err),
      .pin_err     (pin_err)
  );

  wire _unused = &{ena, eng_rdata, eng_done, eng_err, pin_err, bit_tick, baud16_tick, 1'b0};

endmodule
