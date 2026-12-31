/*
 * Copyright (c) 2025 bishamsingh
 * SPDX-License-Identifier: Apache-2.0
 *
 * Round-robin memory arbiter for N engines → shared_mem port B.
 * Cycle A: capture addr/we, drive port B (pending).
 * Cycle B: pulse ack (rdata valid); one holdoff cycle before next grant.
 * Engines must drop req on ack before re-asserting with a new address.
 */

`default_nettype none

module mem_arbiter #(
    parameter integer N     = 4,
    parameter integer DEPTH = 512
) (
    input  wire                     clk,
    input  wire                     rst_n,
    input  wire                     enable,

    input  wire [N-1:0]             req,
    input  wire [N-1:0]             we,
    input  wire [$clog2(DEPTH)-1:0] addr [0:N-1],
    input  wire [7:0]               wdata[0:N-1],
    output wire [N-1:0]             ack,

    output reg                      b_wr_en,
    output reg  [$clog2(DEPTH)-1:0] b_addr,
    output reg  [7:0]               b_wdata
);

  localparam integer AW = $clog2(DEPTH);

  reg [1:0]   rr;
  reg         pending;
  reg         holdoff;
  reg [1:0]   gid;
  reg [N-1:0] ack_r;

  integer i;
  reg [1:0] pick;
  reg       found;

  always @(*) begin
    found = 1'b0;
    pick  = rr;
    for (i = 0; i < N; i = i + 1) begin
      if (!found && req[(rr + i[1:0]) & 2'd3]) begin
        found = 1'b1;
        pick  = (rr + i[1:0]) & 2'd3;
      end
    end
  end

  assign ack = ack_r;

  always @(posedge clk) begin
    if (!rst_n) begin
      rr      <= 2'd0;
      pending <= 1'b0;
      holdoff <= 1'b0;
      gid     <= 2'd0;
      ack_r   <= {N{1'b0}};
      b_wr_en <= 1'b0;
      b_addr  <= {AW{1'b0}};
      b_wdata <= 8'h00;
    end else begin
      ack_r   <= {N{1'b0}};
      b_wr_en <= 1'b0;
      if (!enable) begin
        pending <= 1'b0;
        holdoff <= 1'b0;
      end else if (pending) begin
        ack_r[gid] <= 1'b1;
        pending    <= 1'b0;
        holdoff    <= 1'b1;
      end else if (holdoff) begin
        holdoff <= 1'b0;
      end else if (found) begin
        pending <= 1'b1;
        gid     <= pick;
        b_addr  <= addr[pick];
        b_wdata <= wdata[pick];
        b_wr_en <= we[pick];
        rr      <= pick + 2'd1;
      end
    end
  end

endmodule
