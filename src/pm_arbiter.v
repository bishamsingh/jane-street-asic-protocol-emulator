/*
 * Copyright (c) 2027 bishamsingh
 * SPDX-License-Identifier: Apache-2.0
 *
 * Round-robin pin-manager arbiter (N=4). Yosys-friendly ports.
 */

`default_nettype none

module pm_arbiter (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       enable,

    input  wire [3:0] req,
    input  wire [3:0] cmd0,
    input  wire [3:0] cmd1,
    input  wire [3:0] cmd2,
    input  wire [3:0] cmd3,
    input  wire [3:0] ch0,
    input  wire [3:0] ch1,
    input  wire [3:0] ch2,
    input  wire [3:0] ch3,
    input  wire [7:0] wdata0,
    input  wire [7:0] wdata1,
    input  wire [7:0] wdata2,
    input  wire [7:0] wdata3,
    output wire [3:0] done,
    output wire [3:0] err,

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
    for (i = 0; i < 4; i = i + 1) begin
      if (!found && req[(rr + i[1:0]) & 2'd3]) begin
        found = 1'b1;
        pick  = (rr + i[1:0]) & 2'd3;
      end
    end
  end

  assign pm_req = enable && busy && req[gid];

  assign pm_cmd =
      (gid == 2'd0) ? cmd0 :
      (gid == 2'd1) ? cmd1 :
      (gid == 2'd2) ? cmd2 : cmd3;
  assign pm_ch =
      (gid == 2'd0) ? ch0 :
      (gid == 2'd1) ? ch1 :
      (gid == 2'd2) ? ch2 : ch3;
  assign pm_wdata =
      (gid == 2'd0) ? wdata0 :
      (gid == 2'd1) ? wdata1 :
      (gid == 2'd2) ? wdata2 : wdata3;

  assign done[0] = busy && (gid == 2'd0) && pm_done;
  assign done[1] = busy && (gid == 2'd1) && pm_done;
  assign done[2] = busy && (gid == 2'd2) && pm_done;
  assign done[3] = busy && (gid == 2'd3) && pm_done;
  assign err[0]  = busy && (gid == 2'd0) && pm_err;
  assign err[1]  = busy && (gid == 2'd1) && pm_err;
  assign err[2]  = busy && (gid == 2'd2) && pm_err;
  assign err[3]  = busy && (gid == 2'd3) && pm_err;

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
