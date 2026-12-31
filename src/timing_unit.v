/*
 * Copyright (c) 2027 bishamsingh
 * SPDX-License-Identifier: Apache-2.0
 *
 * Timing unit: bit-time and baud×16 ticks from clk (no PLL).
 * Divisors come from ports (image timing blob / defaults).
 */

`default_nettype none

module timing_unit (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        enable,       // typically run_ready
    input  wire [15:0] bit_div,      // clocks per bit (e.g. 434 @ 50 MHz / 115200)
    input  wire [7:0]  oversample,   // e.g. 16; baud16_div = max(1, bit_div/oversample)
    output reg         bit_tick,
    output reg         baud16_tick
);

  reg [15:0] bit_cnt;
  reg [15:0] os_cnt;
  wire [15:0] os_div =
      (oversample == 8'd0) ? 16'd1 :
      ((bit_div / {8'd0, oversample}) == 16'd0) ? 16'd1 :
      (bit_div / {8'd0, oversample});

  wire [15:0] bit_div_nz = (bit_div == 16'd0) ? 16'd1 : bit_div;

  always @(posedge clk) begin
    if (!rst_n) begin
      bit_cnt     <= 16'd0;
      os_cnt      <= 16'd0;
      bit_tick    <= 1'b0;
      baud16_tick <= 1'b0;
    end else begin
      bit_tick    <= 1'b0;
      baud16_tick <= 1'b0;
      if (!enable) begin
        bit_cnt <= 16'd0;
        os_cnt  <= 16'd0;
      end else begin
        if (bit_cnt >= bit_div_nz - 16'd1) begin
          bit_cnt  <= 16'd0;
          bit_tick <= 1'b1;
        end else begin
          bit_cnt <= bit_cnt + 16'd1;
        end

        if (os_cnt >= os_div - 16'd1) begin
          os_cnt      <= 16'd0;
          baud16_tick <= 1'b1;
        end else begin
          os_cnt <= os_cnt + 16'd1;
        end
      end
    end
  end

endmodule
