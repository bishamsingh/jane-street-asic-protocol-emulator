/*
 * Copyright (c) 2025 bishamsingh
 * SPDX-License-Identifier: Apache-2.0
 *
 * Shared protocol-image Memory: 8192 B via IHP 1P SRAM macro
 * RM_IHPSG13_1P_2048x32_c2_bm_bist (2048 × 32-bit words).
 *
 * External interface stays byte dual-port (A=Loader, B=engines).
 * LOAD vs RUN are phased: mux selects A when !run_ready, else B.
 *
 * Timing: controls are registered into the macro (TT SRAM guidance).
 * Read data is valid on the second rising edge after an address is
 * presented on a_* / b_* (see mem_arbiter / image_loader waits).
 */

`default_nettype none

module shared_mem #(
    parameter integer DEPTH = 8192
) (
    input  wire                       clk,
    input  wire                       rst_n,
    input  wire                       run_ready, // 0=Loader owns port; 1=engines
    // Port A (Loader)
    input  wire                       a_wr_en,
    input  wire [$clog2(DEPTH)-1:0]   a_wr_addr,
    input  wire [7:0]                 a_wr_data,
    input  wire [$clog2(DEPTH)-1:0]   a_rd_addr,
    output reg  [7:0]                 a_rd_data,
    // Port B (engines)
    input  wire                       b_wr_en,
    input  wire [$clog2(DEPTH)-1:0]   b_wr_addr,
    input  wire [7:0]                 b_wr_data,
    input  wire [$clog2(DEPTH)-1:0]   b_rd_addr,
    output reg  [7:0]                 b_rd_data
);

  localparam integer AW = $clog2(DEPTH);

  // ---- Mux Loader vs engines (phased) ----
  wire              use_a   = ~run_ready;
  wire              req_wr  = use_a ? a_wr_en : b_wr_en;
  // Read whenever not writing (keeps DOUT fresh for the active port)
  wire              req_rd  = use_a ? ~a_wr_en : ~b_wr_en;
  wire [AW-1:0]     req_addr = use_a
      ? (a_wr_en ? a_wr_addr : a_rd_addr)
      : (b_wr_en ? b_wr_addr : b_rd_addr);
  wire [7:0]        req_wdata = use_a ? a_wr_data : b_wr_data;

  wire [10:0] word_addr = req_addr[AW-1:2]; // DEPTH=8192 → AW=13; [12:2] = 11 bits
  wire [1:0]  byte_sel  = req_addr[1:0];

  reg        men_q, wen_q, ren_q;
  reg [10:0] addr_q;
  reg [31:0] din_q, bm_q;
  reg        use_a_q, use_a_qq;
  reg [1:0]  byte_sel_q, byte_sel_qq;

  wire [31:0] sram_dout;

  always @(posedge clk) begin
    if (!rst_n) begin
      men_q       <= 1'b0;
      wen_q       <= 1'b0;
      ren_q       <= 1'b0;
      addr_q      <= 11'd0;
      din_q       <= 32'd0;
      bm_q        <= 32'd0;
      use_a_q     <= 1'b1;
      use_a_qq    <= 1'b1;
      byte_sel_q  <= 2'd0;
      byte_sel_qq <= 2'd0;
      a_rd_data   <= 8'h00;
      b_rd_data   <= 8'h00;
    end else begin
      // Register macro inputs (one-cycle delay into SRAM)
      men_q      <= 1'b1;
      wen_q      <= req_wr;
      ren_q      <= req_rd | req_wr; // write-through path allowed; always refresh DOUT
      addr_q     <= word_addr;
      byte_sel_q <= byte_sel;
      use_a_q    <= use_a;
      case (byte_sel)
        2'd0: begin din_q <= {24'd0, req_wdata};           bm_q <= 32'h0000_00FF; end
        2'd1: begin din_q <= {16'd0, req_wdata, 8'd0};     bm_q <= 32'h0000_FF00; end
        2'd2: begin din_q <= {8'd0, req_wdata, 16'd0};     bm_q <= 32'h00FF_0000; end
        default: begin din_q <= {req_wdata, 24'd0};        bm_q <= 32'hFF00_0000; end
      endcase

      // DOUT is from the previous SRAM cycle; pipe selects to match
      use_a_qq    <= use_a_q;
      byte_sel_qq <= byte_sel_q;

      case (byte_sel_qq)
        2'd0: begin
          if (use_a_qq) a_rd_data <= sram_dout[7:0];
          else          b_rd_data <= sram_dout[7:0];
        end
        2'd1: begin
          if (use_a_qq) a_rd_data <= sram_dout[15:8];
          else          b_rd_data <= sram_dout[15:8];
        end
        2'd2: begin
          if (use_a_qq) a_rd_data <= sram_dout[23:16];
          else          b_rd_data <= sram_dout[23:16];
        end
        default: begin
          if (use_a_qq) a_rd_data <= sram_dout[31:24];
          else          b_rd_data <= sram_dout[31:24];
        end
      endcase
    end
  end

  // Instance name "sram" → hierarchical u_mem.sram for LibreLane MACROS / PDN
  RM_IHPSG13_1P_2048x32_c2_bm_bist sram (
      .A_CLK      (clk),
      .A_MEN      (men_q),
      .A_WEN      (wen_q),
      .A_REN      (ren_q),
      .A_ADDR     (addr_q),
      .A_DIN      (din_q),
      .A_DLY      (1'b1),
      .A_DOUT     (sram_dout),
      .A_BM       (bm_q),
      .A_BIST_CLK (1'b0),
      .A_BIST_EN  (1'b0),
      .A_BIST_MEN (1'b0),
      .A_BIST_WEN (1'b0),
      .A_BIST_REN (1'b0),
      .A_BIST_ADDR(11'd0),
      .A_BIST_DIN (32'd0),
      .A_BIST_BM  (32'd0)
  );

endmodule
