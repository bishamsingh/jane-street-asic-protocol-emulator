/*
 * Copyright (c) 2027 bishamsingh
 * SPDX-License-Identifier: Apache-2.0
 *
 * Round-robin memory arbiter (N=4 fixed) → shared_mem port B.
 * Yosys-friendly: no unpacked array ports.
 *
 * After presenting addr/we, waits for the SRAM byte pipe
 * (input reg + macro + byte extract) before pulsing ack.
 */

`default_nettype none

module mem_arbiter #(
    parameter integer DEPTH = 8192
) (
    input  wire                     clk,
    input  wire                     rst_n,
    input  wire                     enable,

    input  wire [3:0]               req,
    input  wire [3:0]               we,
    input  wire [$clog2(DEPTH)-1:0] addr0,
    input  wire [$clog2(DEPTH)-1:0] addr1,
    input  wire [$clog2(DEPTH)-1:0] addr2,
    input  wire [$clog2(DEPTH)-1:0] addr3,
    input  wire [7:0]               wdata0,
    input  wire [7:0]               wdata1,
    input  wire [7:0]               wdata2,
    input  wire [7:0]               wdata3,
    output wire [3:0]               ack,

    output reg                      b_wr_en,
    output reg  [$clog2(DEPTH)-1:0] b_addr,
    output reg  [7:0]               b_wdata
);

  localparam integer AW = $clog2(DEPTH);

  reg [1:0]   rr;
  reg         pending;
  reg [1:0]   pend_cnt;
  reg         holdoff;
  reg [1:0]   gid;
  reg [3:0]   ack_r;
  reg         we_hold;

  integer i;
  reg [1:0]    pick;
  reg          found;
  reg [AW-1:0] pick_addr;
  reg [7:0]    pick_wdata;
  reg          pick_we;

  always @(*) begin
    found      = 1'b0;
    pick       = rr;
    pick_addr  = addr0;
    pick_wdata = wdata0;
    pick_we    = we[0];
    for (i = 0; i < 4; i = i + 1) begin
      if (!found && req[(rr + i[1:0]) & 2'd3]) begin
        found = 1'b1;
        pick  = (rr + i[1:0]) & 2'd3;
        case (pick)
          2'd0: begin pick_addr = addr0; pick_wdata = wdata0; pick_we = we[0]; end
          2'd1: begin pick_addr = addr1; pick_wdata = wdata1; pick_we = we[1]; end
          2'd2: begin pick_addr = addr2; pick_wdata = wdata2; pick_we = we[2]; end
          default: begin pick_addr = addr3; pick_wdata = wdata3; pick_we = we[3]; end
        endcase
      end
    end
  end

  assign ack = ack_r;

  always @(posedge clk) begin
    if (!rst_n) begin
      rr       <= 2'd0;
      pending  <= 1'b0;
      pend_cnt <= 2'd0;
      holdoff  <= 1'b0;
      gid      <= 2'd0;
      ack_r    <= 4'b0;
      b_wr_en  <= 1'b0;
      b_addr   <= {AW{1'b0}};
      b_wdata  <= 8'h00;
      we_hold  <= 1'b0;
    end else begin
      ack_r   <= 4'b0;
      b_wr_en <= 1'b0;
      if (!enable) begin
        pending  <= 1'b0;
        pend_cnt <= 2'd0;
        holdoff  <= 1'b0;
        we_hold  <= 1'b0;
      end else if (pending) begin
        if (pend_cnt != 2'd0) begin
          pend_cnt <= pend_cnt - 2'd1;
          b_wr_en  <= we_hold; // hold write for input-reg capture
        end else begin
          ack_r[gid] <= 1'b1;
          pending    <= 1'b0;
          holdoff    <= 1'b1;
          we_hold    <= 1'b0;
        end
      end else if (holdoff) begin
        holdoff <= 1'b0;
      end else if (found) begin
        pending  <= 1'b1;
        pend_cnt <= 2'd2;
        gid      <= pick;
        b_addr   <= pick_addr;
        b_wdata  <= pick_wdata;
        b_wr_en  <= pick_we;
        we_hold  <= pick_we;
        rr       <= pick + 2'd1;
      end
    end
  end

endmodule
