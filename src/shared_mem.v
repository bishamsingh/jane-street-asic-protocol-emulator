/*
 * Copyright (c) 2025 bishamsingh
 * SPDX-License-Identifier: Apache-2.0
 *
 * Shared protocol-image Memory (default 512 B).
 */

`default_nettype none

module shared_mem #(
    parameter integer DEPTH = 512
) (
    input  wire                       clk,
    input  wire                       rst_n,
    // Write port (Loader)
    input  wire                       wr_en,
    input  wire [$clog2(DEPTH)-1:0]   wr_addr,
    input  wire [7:0]                 wr_data,
    // Read port (Loader check / future engines)
    input  wire [$clog2(DEPTH)-1:0]   rd_addr,
    output reg  [7:0]                 rd_data
);

  reg [7:0] mem [0:DEPTH-1];

  integer i;
  always @(posedge clk) begin
    if (!rst_n) begin
      for (i = 0; i < DEPTH; i = i + 1) mem[i] <= 8'h00;
      rd_data <= 8'h00;
    end else begin
      if (wr_en) mem[wr_addr] <= wr_data;
      rd_data <= mem[rd_addr];
    end
  end

endmodule
