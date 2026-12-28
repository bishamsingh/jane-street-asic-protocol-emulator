/*
 * Copyright (c) 2025 bishamsingh
 * SPDX-License-Identifier: Apache-2.0
 *
 * Tiny Tapeout wrapper around YosysHQ PicoRV32 with host-loadable
 * program/data memory (competition requirement: reprogram after fab).
 */

`default_nettype none

module tt_um_example (
    input  wire [7:0] ui_in,    // Dedicated inputs
    output wire [7:0] uo_out,   // Dedicated outputs
    input  wire [7:0] uio_in,   // IOs: Input path
    output wire [7:0] uio_out,  // IOs: Output path
    output wire [7:0] uio_oe,   // IOs: Enable path (active high: 0=input, 1=output)
    input  wire       ena,      // always 1 when the design is powered, so you can ignore it
    input  wire       clk,      // clock
    input  wire       rst_n     // reset_n - low to reset
);

  // ------------------------------------------------------------------
  // Pin map (host program load + runtime GPIO)
  //   ui_in[0]  PROG_EN   1 = hold CPU in reset; accept host writes
  //   ui_in[1]  PROG_WR   rising edge writes uio_in as next program byte
  //   ui_in[2]  PROG_RST  1 = clear host load address to 0
  //   ui_in[7:3] runtime GPIO inputs (also readable via MMIO)
  //   uio_in    program data byte while PROG_EN=1; GPIO in at runtime
  //   uo_out    MMIO GPIO output (low 8 bits)
  // ------------------------------------------------------------------
  wire prog_en  = ui_in[0];
  wire prog_wr  = ui_in[1];
  wire prog_rst = ui_in[2];

  // CPU runs only when selected, out of reset, and not being programmed.
  wire cpu_resetn = rst_n & ena & ~prog_en;

  // Bidirectional pins stay inputs for now (host data / GPIO in).
  assign uio_out = 8'h00;
  assign uio_oe  = 8'h00;

  // ------------------------------------------------------------------
  // Memory: 64 x 32-bit words (256 bytes), shared instr + data
  // MMIO window: 0x8000_0000 gpio_out, 0x8000_0004 gpio_in
  // ------------------------------------------------------------------
  localparam integer MEM_WORDS = 64;
  localparam [31:0]  GPIO_OUT_ADDR = 32'h8000_0000;
  localparam [31:0]  GPIO_IN_ADDR  = 32'h8000_0004;

  reg [31:0] mem [0:MEM_WORDS-1];
  reg [7:0]  load_addr;
  reg        prog_wr_q;
  reg [7:0]  gpio_out_r;
  reg [31:0] mem_rdata_r;
  reg        mem_ready_r;

  wire        mem_valid;
  wire        mem_instr;
  wire [31:0] mem_addr;
  wire [31:0] mem_wdata;
  wire [ 3:0] mem_wstrb;
  wire        trap;

  wire        cpu_mem_sel = mem_valid && !mem_ready_r && cpu_resetn;
  wire        cpu_ram_sel = cpu_mem_sel && (mem_addr < (MEM_WORDS << 2));
  wire        host_wr_pulse = prog_en && prog_wr && !prog_wr_q;

  assign uo_out = gpio_out_r;

  // Single clocked process owns mem[] / GPIO / load pointer
  always @(posedge clk) begin
    if (!rst_n) begin
      load_addr   <= 8'd0;
      prog_wr_q   <= 1'b0;
      mem_ready_r <= 1'b0;
      mem_rdata_r <= 32'd0;
      gpio_out_r  <= 8'd0;
    end else begin
      prog_wr_q   <= prog_wr;
      mem_ready_r <= 1'b0;

      if (prog_en && prog_rst)
        load_addr <= 8'd0;

      // Host byte-wise program load (little-endian into mem[])
      if (host_wr_pulse) begin
        case (load_addr[1:0])
          2'd0: mem[load_addr[7:2]][ 7: 0] <= uio_in;
          2'd1: mem[load_addr[7:2]][15: 8] <= uio_in;
          2'd2: mem[load_addr[7:2]][23:16] <= uio_in;
          2'd3: mem[load_addr[7:2]][31:24] <= uio_in;
        endcase
        load_addr <= load_addr + 8'd1;
      end else if (cpu_mem_sel) begin
        mem_ready_r <= 1'b1;
        if (mem_addr == GPIO_OUT_ADDR) begin
          mem_rdata_r <= {24'd0, gpio_out_r};
          if (mem_wstrb[0])
            gpio_out_r <= mem_wdata[7:0];
        end else if (mem_addr == GPIO_IN_ADDR) begin
          mem_rdata_r <= {16'd0, uio_in, ui_in};
        end else if (cpu_ram_sel) begin
          mem_rdata_r <= mem[mem_addr[7:2]];
          if (mem_wstrb[0]) mem[mem_addr[7:2]][ 7: 0] <= mem_wdata[ 7: 0];
          if (mem_wstrb[1]) mem[mem_addr[7:2]][15: 8] <= mem_wdata[15: 8];
          if (mem_wstrb[2]) mem[mem_addr[7:2]][23:16] <= mem_wdata[23:16];
          if (mem_wstrb[3]) mem[mem_addr[7:2]][31:24] <= mem_wdata[31:24];
        end else begin
          mem_rdata_r <= 32'd0;
        end
      end
    end
  end

  picorv32 #(
      .ENABLE_COUNTERS     (0),
      .ENABLE_COUNTERS64   (0),
      .ENABLE_REGS_16_31   (0),  // RV32E-ish: 16 regs, smaller area
      .ENABLE_REGS_DUALPORT(1),
      .LATCHED_MEM_RDATA   (0),
      .TWO_STAGE_SHIFT     (1),
      .BARREL_SHIFTER      (0),
      .TWO_CYCLE_COMPARE   (0),
      .TWO_CYCLE_ALU       (0),
      .COMPRESSED_ISA      (0),
      .CATCH_MISALIGN      (0),
      .CATCH_ILLINSN       (0),
      .ENABLE_PCPI         (0),
      .ENABLE_MUL          (0),
      .ENABLE_FAST_MUL     (0),
      .ENABLE_DIV          (0),
      .ENABLE_IRQ          (0),
      .ENABLE_IRQ_QREGS    (0),
      .ENABLE_IRQ_TIMER    (0),
      .ENABLE_TRACE        (0),
      .REGS_INIT_ZERO      (1),
      .PROGADDR_RESET      (32'h0000_0000),
      .STACKADDR           (32'h0000_00fc)  // top of 256-byte RAM
  ) cpu (
      .clk       (clk),
      .resetn    (cpu_resetn),
      .trap      (trap),
      .mem_valid (mem_valid),
      .mem_instr (mem_instr),
      .mem_ready (mem_ready_r),
      .mem_addr  (mem_addr),
      .mem_wdata (mem_wdata),
      .mem_wstrb (mem_wstrb),
      .mem_rdata (mem_rdata_r),
      // Look-ahead unused
      .mem_la_read  (),
      .mem_la_write (),
      .mem_la_addr  (),
      .mem_la_wdata (),
      .mem_la_wstrb (),
      // PCPI unused
      .pcpi_valid (),
      .pcpi_insn  (),
      .pcpi_rs1   (),
      .pcpi_rs2   (),
      .pcpi_wr    (1'b0),
      .pcpi_rd    (32'd0),
      .pcpi_wait  (1'b0),
      .pcpi_ready (1'b0),
      // IRQ unused
      .irq        (32'd0),
      .eoi        (),
      .trace_valid(),
      .trace_data ()
  );

  wire _unused = &{ena, mem_instr, trap, mem_addr[31:8], 1'b0};

endmodule
