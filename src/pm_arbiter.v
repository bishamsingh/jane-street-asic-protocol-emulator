/*
 * Copyright (c) 2025 bishamsingh
 * SPDX-License-Identifier: Apache-2.0
 *
 * Round-robin pin-manager arbiter for N engines.
 */

`default_nettype none

module pm_arbiter #(
    parameter integer N = 4
) (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       enable,

    input  wire [N-1:0] req,
    input  wire [3:0]   cmd  [0:N-1],
    input  wire [3:0]   ch   [0:N-1],
    input  wire [7:0]   wdata[0:N-1],
    output wire [N-1:0] done,
    output wire [N-1:0] err,

    output wire       pm_req,
    output wire [3:0] pm_cmd,
    output wire [3:0] pm_ch,
    output wire [7:0] pm_wdata,
    input  wire       pm_done,
    input  wire       pm_err
);

  reg [1:0] rr;
  reg       busy;
  reg [1:0] gid;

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

  // Present PM request only while busy so done pulses are not lost before grant.
  assign pm_req   = enable && busy && req[gid];
  assign pm_cmd   = cmd[gid];
  assign pm_ch    = ch[gid];
  assign pm_wdata = wdata[gid];

  genvar gi;
  generate
    for (gi = 0; gi < N; gi = gi + 1) begin : g
      assign done[gi] = busy && (gid == gi[1:0]) && pm_done;
      assign err[gi]  = busy && (gid == gi[1:0]) && pm_err;
    end
  endgenerate

  always @(posedge clk) begin
    if (!rst_n) begin
      rr   <= 2'd0;
      busy <= 1'b0;
      gid  <= 2'd0;
    end else if (!enable) begin
      busy <= 1'b0;
    end else if (!busy) begin
      if (found) begin
        busy <= 1'b1;
        gid  <= pick;
        rr   <= pick + 2'd1;
      end
    end else if (pm_done) begin
      busy <= 1'b0;
    end
  end

endmodule
