/*
 * Copyright (c) 2025 bishamsingh
 * SPDX-License-Identifier: Apache-2.0
 *
 * Jane Street protocol-emulator top.
 * Loader + Shared Memory + Timing + Pin manager + Engines ×4.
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

  localparam [15:0] DEFAULT_BIT_DIV = 16'd434;
  localparam [7:0]  DEFAULT_OS      = 8'd16;

  wire load_ack, run_ready, load_err, load_busy;
  wire [7:0] image_n;
  wire load_req, load_done, load_stb;
  wire [7:0] load_data;

  wire           a_wr_en;
  wire [AW-1:0] a_wr_addr;
  wire [7:0]    a_wr_data;
  wire [AW-1:0] a_rd_addr;
  wire [7:0]    a_rd_data;

  wire           b_wr_en;
  wire [AW-1:0] b_addr;
  wire [7:0]    b_wdata;
  wire [7:0]    b_rdata;

  wire bit_tick, baud16_tick, pin_err;

  wire [NUM_ENGINES-1:0] eng_mem_req, eng_mem_we, eng_mem_ack;
  wire [AW-1:0]          eng_mem_addr [0:NUM_ENGINES-1];
  wire [7:0]             eng_mem_wdata[0:NUM_ENGINES-1];

  wire [NUM_ENGINES-1:0] eng_pm_req, eng_pm_done, eng_pm_err;
  wire [3:0]             eng_pm_cmd  [0:NUM_ENGINES-1];
  wire [3:0]             eng_pm_ch   [0:NUM_ENGINES-1];
  wire [7:0]             eng_pm_wdata[0:NUM_ENGINES-1];
  wire [7:0]             pm_rdata;
  wire                   pm_done, pm_err;
  wire                   pm_req;
  wire [3:0]             pm_cmd, pm_ch;
  wire [7:0]             pm_wdata;

  wire [3:0]             eng_irq_raise [0:NUM_ENGINES-1];
  wire [NUM_ENGINES-1:0] eng_irq_strobe;
  reg  [15:0]            irq_sticky;
  wire [NUM_ENGINES-1:0] eng_halted, eng_fault;

  wire [3:0] active_n =
      (image_n == 8'd0) ? 4'd0 :
      (image_n > NUM_ENGINES[7:0]) ? NUM_ENGINES[3:0] : image_n[3:0];

  shared_mem #(.DEPTH(DEPTH)) u_mem (
      .clk       (clk),
      .rst_n     (rst_n),
      .a_wr_en   (a_wr_en),
      .a_wr_addr (a_wr_addr),
      .a_wr_data (a_wr_data),
      .a_rd_addr (a_rd_addr),
      .a_rd_data (a_rd_data),
      .b_wr_en   (b_wr_en),
      .b_wr_addr (b_addr),
      .b_wr_data (b_wdata),
      .b_rd_addr (b_addr),
      .b_rd_data (b_rdata)
  );

  image_loader #(
      .DEPTH(DEPTH), .NUM_ENGINES(NUM_ENGINES), .IMG_VERSION(8'd1)
  ) u_loader (
      .clk(clk), .rst_n(rst_n),
      .load_req(load_req), .load_done(load_done), .load_stb(load_stb), .load_data(load_data),
      .load_ack(load_ack), .run_ready(run_ready), .load_err(load_err), .load_busy(load_busy),
      .image_n(image_n),
      .mem_wr_en(a_wr_en), .mem_wr_addr(a_wr_addr), .mem_wr_data(a_wr_data),
      .mem_rd_addr(a_rd_addr), .mem_rd_data(a_rd_data)
  );

  timing_unit u_timing (
      .clk(clk), .rst_n(rst_n), .enable(run_ready),
      .bit_div(DEFAULT_BIT_DIV), .oversample(DEFAULT_OS),
      .bit_tick(bit_tick), .baud16_tick(baud16_tick)
  );

  mem_arbiter #(.N(NUM_ENGINES), .DEPTH(DEPTH)) u_mem_arb (
      .clk(clk), .rst_n(rst_n), .enable(run_ready),
      .req(eng_mem_req), .we(eng_mem_we), .addr(eng_mem_addr), .wdata(eng_mem_wdata),
      .ack(eng_mem_ack),
      .b_wr_en(b_wr_en), .b_addr(b_addr), .b_wdata(b_wdata)
  );

  pm_arbiter #(.N(NUM_ENGINES)) u_pm_arb (
      .clk(clk), .rst_n(rst_n), .enable(run_ready),
      .req(eng_pm_req), .cmd(eng_pm_cmd), .ch(eng_pm_ch), .wdata(eng_pm_wdata),
      .done(eng_pm_done), .err(eng_pm_err),
      .pm_req(pm_req), .pm_cmd(pm_cmd), .pm_ch(pm_ch), .pm_wdata(pm_wdata),
      .pm_done(pm_done), .pm_err(pm_err)
  );

  pin_manager u_pins (
      .clk(clk), .rst_n(rst_n),
      .ui_in(ui_in), .uo_out(uo_out), .uio_in(uio_in), .uio_out(uio_out), .uio_oe(uio_oe),
      .load_ack(load_ack), .run_ready(run_ready), .load_err(load_err), .load_busy(load_busy),
      .load_req(load_req), .load_done(load_done), .load_stb(load_stb), .load_data(load_data),
      .bit_tick(bit_tick), .baud16_tick(baud16_tick),
      .eng_req(pm_req), .eng_cmd(pm_cmd), .eng_ch(pm_ch), .eng_wdata(pm_wdata),
      .eng_rdata(pm_rdata), .eng_done(pm_done), .eng_err(pm_err),
      .pin_err(pin_err)
  );

  integer ii;
  always @(posedge clk) begin
    if (!rst_n || !run_ready)
      irq_sticky <= 16'h0;
    else begin
      for (ii = 0; ii < NUM_ENGINES; ii = ii + 1)
        if (eng_irq_strobe[ii])
          irq_sticky[eng_irq_raise[ii]] <= 1'b1;
    end
  end

  genvar gi;
  generate
    for (gi = 0; gi < NUM_ENGINES; gi = gi + 1) begin : g_eng
      engine #(.DEPTH(DEPTH), .ENGINE_ID(gi)) u_eng (
          .clk(clk), .rst_n(rst_n), .enable(run_ready), .active_n(active_n),
          .mem_req(eng_mem_req[gi]), .mem_we(eng_mem_we[gi]),
          .mem_addr(eng_mem_addr[gi]), .mem_wdata(eng_mem_wdata[gi]),
          .mem_rdata(b_rdata), .mem_ack(eng_mem_ack[gi]),
          .pm_req(eng_pm_req[gi]), .pm_cmd(eng_pm_cmd[gi]),
          .pm_ch(eng_pm_ch[gi]), .pm_wdata(eng_pm_wdata[gi]),
          .pm_rdata(pm_rdata), .pm_done(eng_pm_done[gi]), .pm_err(eng_pm_err[gi]),
          .irq_lines(irq_sticky),
          .irq_raise(eng_irq_raise[gi]), .irq_strobe(eng_irq_strobe[gi]),
          .halted(eng_halted[gi]), .fault(eng_fault[gi])
      );
    end
  endgenerate

  wire _unused = &{ena, eng_halted, eng_fault, pin_err, 1'b0};

endmodule
