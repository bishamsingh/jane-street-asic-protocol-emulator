/*
 * Copyright (c) 2025 bishamsingh
 * SPDX-License-Identifier: Apache-2.0
 *
 * Host image Loader: streams bytes into shared Memory, checks header.
 *
 * Header (v1):
 *   [0]=0x4A [1]=0x53  MAGIC "JS"
 *   [2] VERSION (=1)
 *   [3] FLAGS
 *   [4] LENGTH_LO  [5] LENGTH_HI   total bytes (LE), 8..DEPTH
 *   [6] HEADER_CRC8 over bytes [0..5]  (CRC-8 poly 0x07, init 0x00)
 *   [7] N          engine count, 1..NUM_ENGINES
 */

`default_nettype none

module image_loader #(
    parameter integer DEPTH       = 8192,
    parameter integer NUM_ENGINES = 4,
    parameter [7:0]   IMG_VERSION = 8'd1
) (
    input  wire                     clk,
    input  wire                     rst_n,

    input  wire                     load_req,
    input  wire                     load_done,
    input  wire                     load_stb,
    input  wire [7:0]               load_data,

    output reg                      load_ack,
    output reg                      run_ready,
    output reg                      load_err,
    output reg                      load_busy,
    output wire [7:0]               image_n,

    output reg                      mem_wr_en,
    output reg  [$clog2(DEPTH)-1:0] mem_wr_addr,
    output reg  [7:0]               mem_wr_data,

    output reg  [$clog2(DEPTH)-1:0] mem_rd_addr,
    input  wire [7:0]               mem_rd_data
);

  localparam integer AW = $clog2(DEPTH);

  localparam [2:0]
      S_IDLE   = 3'd0,
      S_READY  = 3'd1,
      S_WRITE  = 3'd2,
      S_CHECK0 = 3'd3,
      S_CHECK1 = 3'd4,
      S_EVAL   = 3'd5,
      S_DONE   = 3'd6,
      S_ERROR  = 3'd7;

  reg [2:0]          state;
  reg [15:0]         wr_count;
  reg                stb_q;
  wire               stb_rise = load_stb & ~stb_q;

  reg [7:0]          hdr0, hdr1, hdr2, hdr3, hdr4, hdr5, hdr6, hdr7;
  reg [2:0]          chk_idx;
  reg [7:0]          crc_acc;
  reg [1:0]          chk_wait; // SRAM pipe: settle before sampling mem_rd_data

  wire [15:0]        hdr_len = {hdr5, hdr4};
  wire               len_ok =
      (hdr_len >= 16'd8) && (hdr_len <= DEPTH[15:0]) && (wr_count == hdr_len);
  wire               magic_ok = (hdr0 == 8'h4A) && (hdr1 == 8'h53);
  wire               ver_ok   = (hdr2 == IMG_VERSION);
  wire               crc_ok   = (hdr6 == crc_acc);
  wire               n_ok     = (hdr7 >= 8'd1) && (hdr7 <= NUM_ENGINES[7:0]);
  wire               min_bytes_ok = (wr_count >= 16'd8);

  assign image_n = hdr7;

  function automatic [7:0] crc8_update;
    input [7:0] crc_in;
    input [7:0] data;
    integer k;
    reg [7:0] c;
    begin
      c = crc_in ^ data;
      for (k = 0; k < 8; k = k + 1) begin
        if (c[7]) c = {c[6:0], 1'b0} ^ 8'h07;
        else      c = {c[6:0], 1'b0};
      end
      crc8_update = c;
    end
  endfunction

  always @(posedge clk) begin
    if (!rst_n) begin
      state       <= S_IDLE;
      load_ack    <= 1'b0;
      run_ready   <= 1'b0;
      load_err    <= 1'b0;
      load_busy   <= 1'b0;
      mem_wr_en   <= 1'b0;
      mem_wr_addr <= {AW{1'b0}};
      mem_wr_data <= 8'h00;
      mem_rd_addr <= {AW{1'b0}};
      wr_count    <= 16'd0;
      stb_q       <= 1'b0;
      chk_idx     <= 3'd0;
      chk_wait    <= 2'd0;
      crc_acc     <= 8'h00;
      hdr0 <= 8'h00; hdr1 <= 8'h00; hdr2 <= 8'h00; hdr3 <= 8'h00;
      hdr4 <= 8'h00; hdr5 <= 8'h00; hdr6 <= 8'h00; hdr7 <= 8'h00;
    end else begin
      stb_q     <= load_stb;
      mem_wr_en <= 1'b0;

      case (state)
        S_IDLE: begin
          load_ack  <= 1'b0;
          load_busy <= 1'b0;
          if (!run_ready && !load_err && load_req) begin
            wr_count    <= 16'd0;
            mem_wr_addr <= {AW{1'b0}};
            load_ack    <= 1'b1;
            state       <= S_READY;
          end
        end

        S_READY: begin
          load_ack  <= 1'b1;
          load_busy <= 1'b0;
          if (!load_req) begin
            load_ack <= 1'b0;
            state    <= S_IDLE;
          end else if (load_done) begin
            load_ack    <= 1'b0;
            load_busy   <= 1'b1;
            chk_idx     <= 3'd0;
            chk_wait    <= 2'd0;
            crc_acc     <= 8'h00;
            mem_rd_addr <= {AW{1'b0}};
            state       <= S_CHECK0;
          end else if (stb_rise && (wr_count < DEPTH[15:0])) begin
            mem_wr_en   <= 1'b1;
            mem_wr_addr <= wr_count[AW-1:0];
            mem_wr_data <= load_data;
            load_busy   <= 1'b1;
            state       <= S_WRITE;
          end
        end

        S_WRITE: begin
          wr_count  <= wr_count + 16'd1;
          load_busy <= 1'b0;
          state     <= S_READY;
        end

        // Wait for SRAM input-reg + macro + byte extract before sampling
        S_CHECK0: begin
          load_busy <= 1'b1;
          if (chk_wait >= 2'd2) begin
            chk_wait <= 2'd0;
            state    <= S_CHECK1;
          end else begin
            chk_wait <= chk_wait + 2'd1;
          end
        end

        S_CHECK1: begin
          case (chk_idx)
            3'd0: begin hdr0 <= mem_rd_data; crc_acc <= crc8_update(8'h00, mem_rd_data); end
            3'd1: begin hdr1 <= mem_rd_data; crc_acc <= crc8_update(crc_acc, mem_rd_data); end
            3'd2: begin hdr2 <= mem_rd_data; crc_acc <= crc8_update(crc_acc, mem_rd_data); end
            3'd3: begin hdr3 <= mem_rd_data; crc_acc <= crc8_update(crc_acc, mem_rd_data); end
            3'd4: begin hdr4 <= mem_rd_data; crc_acc <= crc8_update(crc_acc, mem_rd_data); end
            3'd5: begin hdr5 <= mem_rd_data; crc_acc <= crc8_update(crc_acc, mem_rd_data); end
            3'd6: begin hdr6 <= mem_rd_data; end
            3'd7: begin hdr7 <= mem_rd_data; end
            default: ;
          endcase

          if (chk_idx == 3'd7) begin
            state <= S_EVAL;
          end else begin
            chk_idx     <= chk_idx + 1'b1;
            mem_rd_addr <= mem_rd_addr + 1'b1;
            chk_wait    <= 2'd0;
            state       <= S_CHECK0;
          end
        end

        S_EVAL: begin
          if (!min_bytes_ok || !magic_ok || !ver_ok || !len_ok || !crc_ok || !n_ok) begin
            load_err  <= 1'b1;
            load_busy <= 1'b0;
            state     <= S_ERROR;
          end else begin
            run_ready <= 1'b1;
            load_busy <= 1'b0;
            state     <= S_DONE;
          end
        end

        S_DONE: begin
          load_busy <= 1'b0;
          load_ack  <= 1'b0;
        end

        S_ERROR: begin
          load_busy <= 1'b0;
          load_ack  <= 1'b0;
        end

        default: state <= S_IDLE;
      endcase
    end
  end

endmodule
