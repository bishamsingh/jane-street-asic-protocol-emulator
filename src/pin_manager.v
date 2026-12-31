/*
 * Copyright (c) 2025 bishamsingh
 * SPDX-License-Identifier: Apache-2.0
 *
 * Pin manager: sole owner of uo_out / uio_oe.
 * LOAD: host CH2–4 ↔ Loader. RUN: CH0/CH1 wire path; load strobes gated off.
 */

`default_nettype none

module pin_manager (
    input  wire       clk,
    input  wire       rst_n,

    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,

    input  wire       load_ack,
    input  wire       run_ready,
    input  wire       load_err,
    input  wire       load_busy,
    output wire       load_req,
    output wire       load_done,
    output wire       load_stb,
    output wire [7:0] load_data,

    input  wire       bit_tick,
    input  wire       baud16_tick,

    input  wire       eng_req,
    input  wire [3:0] eng_cmd,
    input  wire [3:0] eng_ch,
    input  wire [7:0] eng_wdata,
    output reg  [7:0] eng_rdata,
    output reg        eng_done,
    output reg        eng_err,

    output reg        pin_err
);

  assign load_req  = run_ready ? 1'b0 : ui_in[0];
  assign load_done = run_ready ? 1'b0 : ui_in[1];
  assign load_stb  = run_ready ? 1'b0 : ui_in[2];
  assign load_data = uio_in;

  reg tx_level;
  reg rx_q;
  reg rx_rise;
  reg rx_fall;

  wire status_err = load_err | pin_err;

  // Status/TX driven combinationally so LOAD handshake has no extra cycle
  assign uo_out = {run_ready ? tx_level : 1'b0, 3'b000, load_busy, status_err, run_ready, load_ack};
  assign uio_out = 8'h00;
  assign uio_oe  = 8'h00;

  reg wait_hit;

  always @(*) begin
    wait_hit = 1'b0;
    case (eng_wdata[3:0])
      4'd0: wait_hit = (ui_in[7] == 1'b0);
      4'd1: wait_hit = (ui_in[7] == 1'b1);
      4'd2: wait_hit = rx_rise;
      4'd3: wait_hit = rx_fall;
      4'd4: wait_hit = bit_tick;
      4'd5: wait_hit = baud16_tick;
      4'd6: wait_hit = 1'b1; // BYTE_RDY stub
      4'd7: wait_hit = 1'b1; // TX_EMPTY stub
      default: wait_hit = 1'b1;
    endcase
  end

  always @(posedge clk) begin
    if (!rst_n) begin
      tx_level  <= 1'b0;
      rx_q      <= 1'b0;
      rx_rise   <= 1'b0;
      rx_fall   <= 1'b0;
      eng_rdata <= 8'h00;
      eng_done  <= 1'b0;
      eng_err   <= 1'b0;
      pin_err   <= 1'b0;
    end else begin
      eng_done <= 1'b0;
      eng_err  <= 1'b0;

      rx_rise <= (ui_in[7] & ~rx_q);
      rx_fall <= (~ui_in[7] & rx_q);
      rx_q    <= ui_in[7];

      if (eng_req) begin
        case (eng_cmd)
          4'd0: begin // CFG
            eng_done <= 1'b1;
          end
          4'd1: begin // WAIT
            if (wait_hit) eng_done <= 1'b1;
          end
          4'd2: begin // GET
            eng_done <= 1'b1;
            case (eng_ch)
              4'd0: eng_rdata <= {7'b0, ui_in[7]};
              4'd1: eng_rdata <= {7'b0, tx_level};
              4'd3: eng_rdata <= {5'b0, ui_in[2], ui_in[1], ui_in[0]};
              4'd4: eng_rdata <= {4'b0, load_busy, status_err, run_ready, load_ack};
              default: eng_rdata <= 8'h00;
            endcase
          end
          4'd3: begin // PUT
            eng_done <= 1'b1;
            if (eng_ch == 4'd1) tx_level <= eng_wdata[0];
            else pin_err <= 1'b1;
          end
          4'd4: begin // TICK — complete on bit_tick
            if (bit_tick) eng_done <= 1'b1;
          end
          default: begin
            eng_done <= 1'b1;
            eng_err  <= 1'b1;
          end
        endcase
      end
    end
  end

endmodule
