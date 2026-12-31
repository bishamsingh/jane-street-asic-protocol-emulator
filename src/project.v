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

  localparam integer DEPTH       = 8192;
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

  wire [3:0] eng_mem_req, eng_mem_we, eng_mem_ack;
  wire [AW-1:0] eng_mem_addr0, eng_mem_addr1, eng_mem_addr2, eng_mem_addr3;
  wire [7:0] eng_mem_wdata0, eng_mem_wdata1, eng_mem_wdata2, eng_mem_wdata3;

  wire [3:0] eng_pm_req, eng_pm_done, eng_pm_err;
  wire [3:0] eng_pm_cmd0, eng_pm_cmd1, eng_pm_cmd2, eng_pm_cmd3;
  wire [3:0] eng_pm_ch0, eng_pm_ch1, eng_pm_ch2, eng_pm_ch3;
  wire [7:0] eng_pm_wdata0, eng_pm_wdata1, eng_pm_wdata2, eng_pm_wdata3;
  wire [7:0] pm_rdata;
  wire       pm_done, pm_err;
  wire       pm_req;
  wire [3:0] pm_cmd, pm_ch;
  wire [7:0] pm_wdata;

  wire [3:0] eng_irq_raise0, eng_irq_raise1, eng_irq_raise2, eng_irq_raise3;
  wire [3:0] eng_irq_strobe;
  reg  [15:0] irq_sticky;
  wire [3:0] eng_halted, eng_fault;

  wire [3:0] active_n =
      (image_n == 8'd0) ? 4'd0 :
      (image_n > NUM_ENGINES[7:0]) ? NUM_ENGINES[3:0] : image_n[3:0];

  shared_mem #(.DEPTH(DEPTH)) u_mem (
      .clk(clk), .rst_n(rst_n), .run_ready(run_ready),
      .a_wr_en(a_wr_en), .a_wr_addr(a_wr_addr), .a_wr_data(a_wr_data),
      .a_rd_addr(a_rd_addr), .a_rd_data(a_rd_data),
      .b_wr_en(b_wr_en), .b_wr_addr(b_addr), .b_wr_data(b_wdata),
      .b_rd_addr(b_addr), .b_rd_data(b_rdata)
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

  mem_arbiter #(.DEPTH(DEPTH)) u_mem_arb (
      .clk(clk), .rst_n(rst_n), .enable(run_ready),
      .req(eng_mem_req), .we(eng_mem_we),
      .addr0(eng_mem_addr0), .addr1(eng_mem_addr1),
      .addr2(eng_mem_addr2), .addr3(eng_mem_addr3),
      .wdata0(eng_mem_wdata0), .wdata1(eng_mem_wdata1),
      .wdata2(eng_mem_wdata2), .wdata3(eng_mem_wdata3),
      .ack(eng_mem_ack),
      .b_wr_en(b_wr_en), .b_addr(b_addr), .b_wdata(b_wdata)
  );

  pm_arbiter u_pm_arb (
      .clk(clk), .rst_n(rst_n), .enable(run_ready),
      .req(eng_pm_req),
      .cmd0(eng_pm_cmd0), .cmd1(eng_pm_cmd1), .cmd2(eng_pm_cmd2), .cmd3(eng_pm_cmd3),
      .ch0(eng_pm_ch0), .ch1(eng_pm_ch1), .ch2(eng_pm_ch2), .ch3(eng_pm_ch3),
      .wdata0(eng_pm_wdata0), .wdata1(eng_pm_wdata1),
      .wdata2(eng_pm_wdata2), .wdata3(eng_pm_wdata3),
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

  always @(posedge clk) begin
    if (!rst_n || !run_ready)
      irq_sticky <= 16'h0;
    else begin
      if (eng_irq_strobe[0]) irq_sticky[eng_irq_raise0] <= 1'b1;
      if (eng_irq_strobe[1]) irq_sticky[eng_irq_raise1] <= 1'b1;
      if (eng_irq_strobe[2]) irq_sticky[eng_irq_raise2] <= 1'b1;
      if (eng_irq_strobe[3]) irq_sticky[eng_irq_raise3] <= 1'b1;
    end
  end

  engine #(.DEPTH(DEPTH), .ENGINE_ID(0)) u_eng0 (
      .clk(clk), .rst_n(rst_n), .enable(run_ready), .active_n(active_n),
      .mem_req(eng_mem_req[0]), .mem_we(eng_mem_we[0]),
      .mem_addr(eng_mem_addr0), .mem_wdata(eng_mem_wdata0),
      .mem_rdata(b_rdata), .mem_ack(eng_mem_ack[0]),
      .pm_req(eng_pm_req[0]), .pm_cmd(eng_pm_cmd0),
      .pm_ch(eng_pm_ch0), .pm_wdata(eng_pm_wdata0),
      .pm_rdata(pm_rdata), .pm_done(eng_pm_done[0]), .pm_err(eng_pm_err[0]),
      .irq_lines(irq_sticky), .irq_raise(eng_irq_raise0), .irq_strobe(eng_irq_strobe[0]),
      .halted(eng_halted[0]), .fault(eng_fault[0])
  );
  engine #(.DEPTH(DEPTH), .ENGINE_ID(1)) u_eng1 (
      .clk(clk), .rst_n(rst_n), .enable(run_ready), .active_n(active_n),
      .mem_req(eng_mem_req[1]), .mem_we(eng_mem_we[1]),
      .mem_addr(eng_mem_addr1), .mem_wdata(eng_mem_wdata1),
      .mem_rdata(b_rdata), .mem_ack(eng_mem_ack[1]),
      .pm_req(eng_pm_req[1]), .pm_cmd(eng_pm_cmd1),
      .pm_ch(eng_pm_ch1), .pm_wdata(eng_pm_wdata1),
      .pm_rdata(pm_rdata), .pm_done(eng_pm_done[1]), .pm_err(eng_pm_err[1]),
      .irq_lines(irq_sticky), .irq_raise(eng_irq_raise1), .irq_strobe(eng_irq_strobe[1]),
      .halted(eng_halted[1]), .fault(eng_fault[1])
  );
  engine #(.DEPTH(DEPTH), .ENGINE_ID(2)) u_eng2 (
      .clk(clk), .rst_n(rst_n), .enable(run_ready), .active_n(active_n),
      .mem_req(eng_mem_req[2]), .mem_we(eng_mem_we[2]),
      .mem_addr(eng_mem_addr2), .mem_wdata(eng_mem_wdata2),
      .mem_rdata(b_rdata), .mem_ack(eng_mem_ack[2]),
      .pm_req(eng_pm_req[2]), .pm_cmd(eng_pm_cmd2),
      .pm_ch(eng_pm_ch2), .pm_wdata(eng_pm_wdata2),
      .pm_rdata(pm_rdata), .pm_done(eng_pm_done[2]), .pm_err(eng_pm_err[2]),
      .irq_lines(irq_sticky), .irq_raise(eng_irq_raise2), .irq_strobe(eng_irq_strobe[2]),
      .halted(eng_halted[2]), .fault(eng_fault[2])
  );
  engine #(.DEPTH(DEPTH), .ENGINE_ID(3)) u_eng3 (
      .clk(clk), .rst_n(rst_n), .enable(run_ready), .active_n(active_n),
      .mem_req(eng_mem_req[3]), .mem_we(eng_mem_we[3]),
      .mem_addr(eng_mem_addr3), .mem_wdata(eng_mem_wdata3),
      .mem_rdata(b_rdata), .mem_ack(eng_mem_ack[3]),
      .pm_req(eng_pm_req[3]), .pm_cmd(eng_pm_cmd3),
      .pm_ch(eng_pm_ch3), .pm_wdata(eng_pm_wdata3),
      .pm_rdata(pm_rdata), .pm_done(eng_pm_done[3]), .pm_err(eng_pm_err[3]),
      .irq_lines(irq_sticky), .irq_raise(eng_irq_raise3), .irq_strobe(eng_irq_strobe[3]),
      .halted(eng_halted[3]), .fault(eng_fault[3])
  );

  wire _unused = &{ena, eng_halted, eng_fault, pin_err, 1'b0};

endmodule
