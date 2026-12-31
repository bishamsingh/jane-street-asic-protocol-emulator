/*
 * Copyright (c) 2025 bishamsingh
 * SPDX-License-Identifier: Apache-2.0
 *
 * Shared protocol-image Memory (default 512 B), dual read/write ports.
 * Port A: Loader. Port B: engines (via arbiter).
 */

`default_nettype none

module shared_mem #(
    parameter integer DEPTH = 512
) (
    input  wire                       clk,
    input  wire                       rst_n,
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

  reg [7:0] mem [0:DEPTH-1];

  integer i;
  always @(posedge clk) begin
    if (!rst_n) begin
      for (i = 0; i < DEPTH; i = i + 1) mem[i] <= 8'h00;
      a_rd_data <= 8'h00;
      b_rd_data <= 8'h00;
    end else begin
      if (a_wr_en) mem[a_wr_addr] <= a_wr_data;
      else if (b_wr_en) mem[b_wr_addr] <= b_wr_data;
      a_rd_data <= mem[a_rd_addr];
      b_rd_data <= mem[b_rd_addr];
    end
  end

endmodule
