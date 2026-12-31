/*
 * Copyright (c) 2025 bishamsingh
 * SPDX-License-Identifier: Apache-2.0
 *
 * Jane Street protocol-emulator top.
 * Loader + shared Memory (512 B). Engines / Timing / pin managers follow.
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

  // LOAD pins (DESIGN pin-manager CH3 / CH4 / CH2)
  wire load_req  = ui_in[0];
  wire load_done = ui_in[1];
  wire load_stb  = ui_in[2];
  wire [7:0] load_data = uio_in;

  wire load_ack;
  wire run_ready;
  wire load_err;
  wire load_busy;

  wire             mem_wr_en;
  wire [AW-1:0]   mem_wr_addr;
  wire [7:0]      mem_wr_data;
  wire [AW-1:0]   mem_rd_addr;
  wire [7:0]      mem_rd_data;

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

  // CH4 status on uo[3:0]; TX (uo[7]) idle until engines
  assign uo_out = {1'b0, 3'b000, load_busy, load_err, run_ready, load_ack};

  // LOAD: uio is input data bus
  assign uio_out = 8'h00;
  assign uio_oe  = 8'h00;

  wire _unused = &{ena, ui_in[7:3], 1'b0};

endmodule
