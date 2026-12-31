/*
 * Copyright (c) 2027 bishamsingh
 * SPDX-License-Identifier: Apache-2.0
 *
 * PIO-class execution engine (16-bit LE ISA).
 *
 * Memory port B (req/ack): assert mem_req until mem_ack; on ack sample
 * mem_rdata (reads) and drop mem_req on the following cycle (or retarget
 * addr and keep req for a back-to-back transfer). Writes use the same
 * handshake with mem_we/mem_wdata. pm_req is held until pm_done.
 */

`default_nettype none

module engine #(
  parameter integer DEPTH     = 8192,
  parameter integer ENGINE_ID = 0
) (
  input  wire clk,
  input  wire rst_n,
  input  wire enable,
  input  wire [3:0] active_n,

  output reg        mem_req,
  output reg        mem_we,
  output reg [$clog2(DEPTH)-1:0] mem_addr,
  output reg [7:0]  mem_wdata,
  input  wire [7:0] mem_rdata,
  input  wire       mem_ack,

  output reg        pm_req,
  output reg [3:0]  pm_cmd,
  output reg [3:0]  pm_ch,
  output reg [7:0]  pm_wdata,
  input  wire [7:0] pm_rdata,
  input  wire       pm_done,
  input  wire       pm_err,

  input  wire [15:0] irq_lines,
  output reg  [3:0]  irq_raise,
  output reg         irq_strobe,

  output wire        halted,
  output wire        fault
);

  localparam integer AW = $clog2(DEPTH);
  localparam integer DESC_OFF = 8 + (4 * ENGINE_ID);
  localparam [15:0]  TBL_BASE = 16'h0180;
  localparam [15:0]  DEPTH16  = DEPTH[15:0];

  localparam [3:0]
      OP_JMP      = 4'h0,
      OP_JMP_Z    = 4'h1,
      OP_JMP_NZ   = 4'h2,
      OP_JMP_C    = 4'h3,
      OP_JMP_NC   = 4'h4,
      OP_WAIT_IRQ = 4'h5,
      OP_IRQ      = 4'h6,
      OP_HALT     = 4'h7,
      OP_SET      = 4'h8,
      OP_MOV      = 4'h9,
      OP_ALU      = 4'hA,
      OP_SHIFT    = 4'hB,
      OP_PM       = 4'hC,
      OP_LDST     = 4'hD,
      OP_LD_TBL   = 4'hE,
      OP_CRC8     = 4'hF;

  localparam [3:0]
      S_IDLE    = 4'd0,
      S_DESC    = 4'd1,
      S_FETCH0  = 4'd2,
      S_FETCH1  = 4'd3,
      S_LIT0    = 4'd4,
      S_LIT1    = 4'd5,
      S_EXEC    = 4'd6,
      S_MEM     = 4'd7,
      S_PM      = 4'd8,
      S_WAITIRQ = 4'd9,
      S_HALTED  = 4'd10;

  reg [3:0]  state;
  reg [15:0] pc;
  reg [7:0]  x_reg, y_reg, osr, isr;
  reg [3:0]  p_ch;
  reg        flag_z, flag_c;
  reg        halted_r, fault_r;

  reg [7:0]  insn_lo, insn_hi;
  reg [7:0]  lit_lo, lit_hi;
  reg [1:0]  desc_idx;
  reg        lit_ready; // 1 = LIT already fetched for current insn
  reg        mem_is_st;
  reg        enable_q;

  wire [15:0] insn = {insn_hi, insn_lo};
  wire [3:0]  op   = insn[15:12];
  wire [3:0]  a    = insn[11:8];
  wire [7:0]  b    = insn[7:0];
  wire [15:0] lit  = {lit_hi, lit_lo};

  wire need_lit =
      ((op <= OP_JMP_NC) || (op == OP_LDST)) && a[3];

  wire enable_rise = enable & ~enable_q;
  wire eng_active  = (ENGINE_ID < active_n);

  assign halted = halted_r;
  assign fault  = fault_r;

  function automatic [7:0] crc8_update;
    input [7:0] crc_in;
    input [7:0] data;
    input [7:0] poly;
    integer k;
    reg [7:0] c;
    begin
      c = crc_in ^ data;
      for (k = 0; k < 8; k = k + 1) begin
        if (c[7]) c = {c[6:0], 1'b0} ^ poly;
        else      c = {c[6:0], 1'b0};
      end
      crc8_update = c;
    end
  endfunction

  function automatic [7:0] shift_out;
    input [7:0] data;
    input [2:0] n_m1;
    integer i;
    reg [7:0] t;
    begin
      t = data;
      for (i = 0; i < 8; i = i + 1) begin
        if (i <= n_m1)
          t = {1'b0, t[7:1]};
      end
      shift_out = t;
    end
  endfunction

  function automatic shift_out_c;
    input [7:0] data;
    input [2:0] n_m1;
    input       c_in;
    integer i;
    reg [7:0] t;
    reg       cbit;
    begin
      t = data;
      cbit = c_in;
      for (i = 0; i < 8; i = i + 1) begin
        if (i <= n_m1) begin
          cbit = t[0];
          t = {1'b0, t[7:1]};
        end
      end
      shift_out_c = cbit;
    end
  endfunction

  function automatic [7:0] shift_in;
    input [7:0] data;
    input [2:0] n_m1;
    input       c_in;
    integer i;
    reg [7:0] t;
    begin
      t = data;
      for (i = 0; i < 8; i = i + 1) begin
        if (i <= n_m1)
          t = {t[6:0], c_in};
      end
      shift_in = t;
    end
  endfunction

  function automatic [7:0] rd_reg;
    input [1:0] sel;
    begin
      case (sel)
        2'd0: rd_reg = x_reg;
        2'd1: rd_reg = y_reg;
        2'd2: rd_reg = osr;
        2'd3: rd_reg = isr;
        default: rd_reg = 8'h00;
      endcase
    end
  endfunction

  wire alu_dst_bad   = (op == OP_ALU) && (a[3:2] >= 2'd2);
  wire shift_bad     = (op == OP_SHIFT) && (b != 8'h00);
  // A[3]=1 requests LIT only on JMP*/LD/ST. SHIFT uses A[3] for IN vs OUT.
  wire lit_op_bad    = a[3] && !((op <= OP_JMP_NC) || (op == OP_LDST) || (op == OP_SHIFT));
  wire jmp_a_bad     = (op <= OP_JMP_NC) && (a[2:0] != 3'b000);
  wire irq_a_bad     = ((op == OP_WAIT_IRQ) || (op == OP_IRQ)) &&
                       ((a != 4'h0) || (b[7:4] != 4'h0));
  wire halt_bad      = (op == OP_HALT) && ((a != 4'h0) || (b != 8'h00));
  wire set_bad       = (op == OP_SET) && (a[3:2] != 2'b00);
  wire mov_bad       = (op == OP_MOV) && ((a[3:2] != 2'b00) || (b[7:2] != 6'b0));
  wire pm_cmd_bad    = (op == OP_PM) && (a >= 4'd5);
  wire pm_getput_bad = (op == OP_PM) && ((a == 4'd2) || (a == 4'd3)) && (b != 8'h00);
  wire pm_wait_bad   = (op == OP_PM) && ((a == 4'd1) || (a == 4'd4)) && (b[7:4] != 4'h0);
  wire pm_tick_bad   = (op == OP_PM) && (a == 4'd4) &&
                       !((b[3:0] == 4'd4) || (b[3:0] == 4'd5));
  wire ldst_a_bad    = (op == OP_LDST) && (a[2:1] != 2'b00);
  wire ldtbl_bad     = (op == OP_LD_TBL) && (a != 4'h0);
  wire crc_bad       = (op == OP_CRC8) && (a != 4'h0);

  wire insn_illegal =
      alu_dst_bad | shift_bad | lit_op_bad | jmp_a_bad | irq_a_bad |
      halt_bad | set_bad | mov_bad | pm_cmd_bad | pm_getput_bad |
      pm_wait_bad | pm_tick_bad | ldst_a_bad | ldtbl_bad | crc_bad;

  wire [15:0] ldst_addr16 = a[3] ? lit : {8'h00, b};
  wire [15:0] tbl_raw =
      TBL_BASE + {4'b0, b, 4'b0} + {8'h00, y_reg};
  wire [15:0] tbl_clip =
      (tbl_raw >= DEPTH16) ? (DEPTH16 - 16'd1) : tbl_raw;

  wire ldst_oob   = (op == OP_LDST) && (ldst_addr16 >= DEPTH16);
  wire fetch0_oob = (pc >= DEPTH16);
  wire fetch1_oob = ((pc + 16'd1) >= DEPTH16);
  wire lit0_oob   = ((pc + 16'd2) >= DEPTH16);
  wire lit1_oob   = ((pc + 16'd3) >= DEPTH16);

  wire jmp_take =
      (op == OP_JMP)    ? 1'b1 :
      (op == OP_JMP_Z)  ? flag_z :
      (op == OP_JMP_NZ) ? ~flag_z :
      (op == OP_JMP_C)  ? flag_c :
      (op == OP_JMP_NC) ? ~flag_c :
      1'b0;

  wire [15:0] jmp_tgt      = a[3] ? lit : {8'h00, b};
  wire [15:0] pc_next_fall = need_lit ? (pc + 16'd4) : (pc + 16'd2);

  wire [7:0] crc_poly = (b == 8'h00) ? 8'h07 : b;
  wire [7:0] crc_y    = crc8_update(y_reg, x_reg, crc_poly);

  wire [7:0] alu_src = (a[3:2] == 2'd0) ? x_reg : y_reg;
  wire [8:0] alu_add = {1'b0, alu_src} + {1'b0, b};
  wire [8:0] alu_sub = {1'b0, alu_src} - {1'b0, b};
  wire [7:0] alu_and = alu_src & b;
  wire [7:0] alu_xor = alu_src ^ b;
  wire [7:0] alu_res =
      (a[1:0] == 2'd0) ? alu_add[7:0] :
      (a[1:0] == 2'd1) ? alu_sub[7:0] :
      (a[1:0] == 2'd2) ? alu_and :
                         alu_xor;
  wire alu_c_new =
      (a[1:0] == 2'd0) ? alu_add[8] :
      (a[1:0] == 2'd1) ? alu_sub[8] :
      flag_c;

  task automatic do_fault;
    begin
      halted_r   <= 1'b1;
      fault_r    <= 1'b1;
      mem_req    <= 1'b0;
      mem_we     <= 1'b0;
      pm_req     <= 1'b0;
      irq_strobe <= 1'b0;
      lit_ready  <= 1'b0;
      state      <= S_HALTED;
    end
  endtask

  task automatic do_halt;
    begin
      halted_r   <= 1'b1;
      mem_req    <= 1'b0;
      mem_we     <= 1'b0;
      pm_req     <= 1'b0;
      irq_strobe <= 1'b0;
      lit_ready  <= 1'b0;
      state      <= S_HALTED;
    end
  endtask

  always @(posedge clk) begin
    if (!rst_n) begin
      state      <= S_IDLE;
      pc         <= 16'd0;
      x_reg      <= 8'h00;
      y_reg      <= 8'h00;
      osr        <= 8'h00;
      isr        <= 8'h00;
      p_ch       <= 4'h0;
      flag_z     <= 1'b0;
      flag_c     <= 1'b0;
      halted_r   <= 1'b0;
      fault_r    <= 1'b0;
      mem_req    <= 1'b0;
      mem_we     <= 1'b0;
      mem_addr   <= {AW{1'b0}};
      mem_wdata  <= 8'h00;
      pm_req     <= 1'b0;
      pm_cmd     <= 4'h0;
      pm_ch      <= 4'h0;
      pm_wdata   <= 8'h00;
      irq_raise  <= 4'h0;
      irq_strobe <= 1'b0;
      insn_lo    <= 8'h00;
      insn_hi    <= 8'h00;
      lit_lo     <= 8'h00;
      lit_hi     <= 8'h00;
      desc_idx   <= 2'd0;
      lit_ready  <= 1'b0;
      mem_is_st  <= 1'b0;
      enable_q   <= 1'b0;
    end else begin
      enable_q   <= enable;
      irq_strobe <= 1'b0;

      case (state)
        S_IDLE: begin
          mem_req <= 1'b0;
          mem_we  <= 1'b0;
          pm_req  <= 1'b0;
          if (enable_rise) begin
            if (!eng_active) begin
              do_halt;
            end else begin
              halted_r  <= 1'b0;
              fault_r   <= 1'b0;
              lit_ready <= 1'b0;
              desc_idx  <= 2'd0;
              mem_req   <= 1'b1;
              mem_we    <= 1'b0;
              mem_addr  <= DESC_OFF[AW-1:0];
              state     <= S_DESC;
            end
          end
        end

        S_DESC: begin
          if (mem_ack) begin
            mem_req <= 1'b0;
            case (desc_idx)
              2'd0: begin
                pc[7:0]  <= mem_rdata;
                desc_idx <= 2'd1;
                mem_addr <= DESC_OFF[AW-1:0] + 1'b1;
              end
              2'd1: begin
                pc[15:8] <= mem_rdata;
                desc_idx <= 2'd2;
                mem_addr <= DESC_OFF[AW-1:0] + 2'd2;
              end
              2'd2: begin
                p_ch     <= mem_rdata[3:0];
                desc_idx <= 2'd3;
                mem_addr <= DESC_OFF[AW-1:0] + 2'd3;
              end
              default: begin
                state <= S_FETCH0;
              end
            endcase
          end else if (!mem_req && desc_idx != 2'd0) begin
            // After first byte: re-request while desc_idx is 1,2,3
            // desc_idx 0 initial req comes from IDLE; after idx advances from 0
            // this path fires for 1,2,3 before default moves to FETCH0
            mem_req <= 1'b1;
            mem_we  <= 1'b0;
          end else if (!mem_req && desc_idx == 2'd0) begin
            // Should not happen after IDLE set req; if req dropped without ack, retry
            mem_req  <= 1'b1;
            mem_we   <= 1'b0;
            mem_addr <= DESC_OFF[AW-1:0];
          end
        end

        S_FETCH0: begin
          if (!enable) begin
            mem_req <= 1'b0;
          end else if (fetch0_oob) begin
            do_fault;
          end else if (mem_ack) begin
            insn_lo <= mem_rdata;
            mem_req <= 1'b0;
            if (fetch1_oob) do_fault;
            else begin
              mem_addr <= pc[AW-1:0] + 1'b1;
              state    <= S_FETCH1;
            end
          end else if (!mem_req) begin
            mem_req  <= 1'b1;
            mem_we   <= 1'b0;
            mem_addr <= pc[AW-1:0];
          end
        end

        S_FETCH1: begin
          if (mem_ack) begin
            insn_hi   <= mem_rdata;
            mem_req   <= 1'b0;
            lit_ready <= 1'b0;
            state     <= S_EXEC;
          end else if (!mem_req) begin
            mem_req  <= 1'b1;
            mem_we   <= 1'b0;
            mem_addr <= pc[AW-1:0] + 1'b1;
          end
        end

        S_LIT0: begin
          if (lit0_oob) begin
            do_fault;
          end else if (mem_ack) begin
            lit_lo  <= mem_rdata;
            mem_req <= 1'b0;
            if (lit1_oob) do_fault;
            else begin
              mem_addr <= pc[AW-1:0] + 2'd3;
              state    <= S_LIT1;
            end
          end else if (!mem_req) begin
            mem_req  <= 1'b1;
            mem_we   <= 1'b0;
            mem_addr <= pc[AW-1:0] + 2'd2;
          end
        end

        S_LIT1: begin
          if (mem_ack) begin
            lit_hi    <= mem_rdata;
            mem_req   <= 1'b0;
            lit_ready <= 1'b1;
            state     <= S_EXEC;
          end else if (!mem_req) begin
            mem_req  <= 1'b1;
            mem_we   <= 1'b0;
            mem_addr <= pc[AW-1:0] + 2'd3;
          end
        end

        S_EXEC: begin
          if (need_lit && !lit_ready) begin
            state <= S_LIT0;
          end else if (insn_illegal) begin
            do_fault;
          end else begin
            lit_ready <= 1'b0;
            case (op)
              OP_JMP, OP_JMP_Z, OP_JMP_NZ, OP_JMP_C, OP_JMP_NC: begin
                if (jmp_take) pc <= jmp_tgt;
                else          pc <= pc_next_fall;
                state <= S_FETCH0;
              end

              OP_WAIT_IRQ: begin
                state <= S_WAITIRQ;
              end

              OP_IRQ: begin
                irq_raise  <= b[3:0];
                irq_strobe <= 1'b1;
                pc         <= pc_next_fall;
                state      <= S_FETCH0;
              end

              OP_HALT: begin
                do_halt;
              end

              OP_SET: begin
                case (a[1:0])
                  2'd0: x_reg <= b;
                  2'd1: y_reg <= b;
                  2'd2: osr   <= b;
                  2'd3: isr   <= b;
                  default: ;
                endcase
                pc    <= pc_next_fall;
                state <= S_FETCH0;
              end

              OP_MOV: begin
                case (a[1:0])
                  2'd0: x_reg <= rd_reg(b[1:0]);
                  2'd1: y_reg <= rd_reg(b[1:0]);
                  2'd2: osr   <= rd_reg(b[1:0]);
                  2'd3: isr   <= rd_reg(b[1:0]);
                  default: ;
                endcase
                pc    <= pc_next_fall;
                state <= S_FETCH0;
              end

              OP_ALU: begin
                if (a[3:2] == 2'd0) x_reg <= alu_res;
                else                y_reg <= alu_res;
                flag_z <= (alu_res == 8'h00);
                if ((a[1:0] == 2'd0) || (a[1:0] == 2'd1))
                  flag_c <= alu_c_new;
                pc    <= pc_next_fall;
                state <= S_FETCH0;
              end

              OP_SHIFT: begin
                if (!a[3]) begin
                  flag_c <= shift_out_c(osr, a[2:0], flag_c);
                  osr    <= shift_out(osr, a[2:0]);
                end else begin
                  isr <= shift_in(isr, a[2:0], flag_c);
                end
                pc    <= pc_next_fall;
                state <= S_FETCH0;
              end

              OP_PM: begin
                pm_req   <= 1'b1;
                pm_cmd   <= a;
                pm_ch    <= p_ch;
                pm_wdata <= (a == 4'd3) ? osr :
                            (a == 4'd2) ? 8'h00 : b;
                state    <= S_PM;
              end

              OP_LDST: begin
                if (ldst_oob) begin
                  do_fault;
                end else begin
                  mem_is_st <= a[0];
                  mem_req   <= 1'b1;
                  mem_we    <= a[0];
                  mem_addr  <= ldst_addr16[AW-1:0];
                  mem_wdata <= x_reg;
                  state     <= S_MEM;
                end
              end

              OP_LD_TBL: begin
                mem_is_st <= 1'b0;
                mem_req   <= 1'b1;
                mem_we    <= 1'b0;
                mem_addr  <= tbl_clip[AW-1:0];
                state     <= S_MEM;
              end

              OP_CRC8: begin
                y_reg  <= crc_y;
                flag_z <= (crc_y == 8'h00);
                pc     <= pc_next_fall;
                state  <= S_FETCH0;
              end

              default: do_fault;
            endcase
          end
        end

        S_MEM: begin
          if (mem_ack) begin
            mem_req <= 1'b0;
            mem_we  <= 1'b0;
            if (!mem_is_st)
              x_reg <= mem_rdata;
            pc    <= pc_next_fall;
            state <= S_FETCH0;
          end
        end

        S_PM: begin
          if (pm_done) begin
            pm_req <= 1'b0;
            if (pm_cmd == 4'd2)
              isr <= pm_rdata;
            pc    <= pc_next_fall;
            state <= S_FETCH0;
          end
        end

        S_WAITIRQ: begin
          if (irq_lines[b[3:0]]) begin
            pc    <= pc_next_fall;
            state <= S_FETCH0;
          end
        end

        S_HALTED: begin
          mem_req    <= 1'b0;
          mem_we     <= 1'b0;
          pm_req     <= 1'b0;
          irq_strobe <= 1'b0;
        end

        default: do_fault;
      endcase
    end
  end

endmodule
