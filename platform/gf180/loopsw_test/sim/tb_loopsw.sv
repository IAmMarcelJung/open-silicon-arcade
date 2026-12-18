// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0
// tb_loopsw: loopsw_top (zero-delay cells, short window, RegFile port B with a T_LOOP read delay) driven as
// pico/loopsw_run.py does; writes a log (+OUT) that sim/check.py checks:
//   M <32 hex>              model contents at the first frame (power-up)
//   F <label> <hex frame>   every frame received, labelled with the step it belongs to
//   P <set> <psel> <a> <b> <a2> <b2> <nz>  probe pad rising edges in N_CNT clk with pen = 1 (loop taps; probe LUT
//                           outputs forced to the function tools/loopsw_fasm.py patches in: the RTL holds placeholders),
//                           the same on the scope copies (SCOPE = 1, else -1), driven nc pads other than the copies
//   S <scope> <bd_reg>      the variant (parameters SCOPE, BD_REG = loopsw_top's; iverilog -P)
//   I <set> <a> <b> <inj>   the same with the inject pin toggling (psel 0), and the inject rising edges
//   Z <set> <a> <b> <a2> <b2>  probe pads (and their scope copies, SCOPE = 0: 1) high-Z (1) with pen = 0
// Steps: reset held (pads must be Z, flops random -> no write), power-up frames, then per content set of +SETS (one
// line of 32 hex words per set): write, frames, probes, inject, Z; then a ruler fault window (near chain node 5 one clk
// late: near taps 5..11 fail; far sticky 3 forced for PULSE_CLK clk) and a reset pulse (contents must survive).
`timescale 1ns/1ps
`default_nettype none
module tb_loopsw #(parameter SCOPE = 0, parameter [0:0] BD_REG = 1'b0);
  localparam real T_CLK = 100.0;
  localparam real T_LOOP = 37.0;
  localparam real T_INJ = 230.0;         // inject square wave period
  localparam BAUD_DIV = 16;
  localparam WIN_T = 9;                  // window 8192 clk > frame 6560 clk
  localparam N_BYTES = 41;
  localparam RF_WORDS = 32;
  localparam MAX_SETS = 16;
  localparam N_CNT = 2000;               // clk per probe count
  localparam RST_CLK = 64;
  localparam PULSE_CLK = 3;
  localparam PULSE_AT = 100;
  localparam HALF_BIT = BAUD_DIV / 2;
  localparam [7:0] CMD_WRITE = 8'h57, CMD_CFG = 8'h60, CFG_PSEL = 8'h01, CFG_PEN = 8'h02;
  localparam TIMEOUT_CLK = 4000000;
  localparam LABEL_W = 8 * 16;
  localparam SCOPE_A_NC = 14, SCOPE_B_NC = 16;   // = loopsw_top
  localparam NO_COPY = -1;

  integer seed = 7;
  reg clk = 0, rst_n = 0, rx = 1, inject = 0, inj_on = 0;
  wire tx, pa, pb;
  localparam N_NC = 42;                  // = loopsw_top
  wire [N_NC-1:0] nc;
  always #(T_CLK / 2) clk = !clk;
  always begin
    #(T_INJ / 2);
    inject = inj_on ? !inject : 1'b0;
  end

  loopsw_top #(.WIN_T(WIN_T), .SCOPE(SCOPE), .BD_REG(BD_REG)) dut (.rx(rx), .uart_tx(tx), .rst_n(rst_n), .probe_a_p(pa), .inject(inject),
                                   .probe_b_p(pb), .nc(nc));
  defparam dut.rf.T_B = T_LOOP;
  // probe LUT functions as tools/loopsw_fasm.py patches them
  wire probe_a_fn = dut.inject ^ dut.lsw_b0;
  wire probe_b_fn = dut.inject ^ (dut.psel ? dut.lsw_b3 : dut.lsw_b1);
  initial begin
    force dut.probe_a = probe_a_fn;
    force dut.probe_b = probe_b_fn;
  end

  // ruler fault: near chain node 5 replaced by its value one clk late
  reg late = 0;
  always @(posedge clk) late <= dut.ruler.near_n4_l.O;

  integer fd, nfr = 0, i, k, n_sets, na, nb, ninj, na2, nb2, nz;
  wire pa2 = nc[SCOPE_A_NC], pb2 = nc[SCOPE_B_NC];
  function automatic integer n_driven;           // nc pads not high-Z, the scope copies left out
    integer j;
    begin
      n_driven = 0;
      for (j = 0; j < N_NC; j = j + 1)
        if (nc[j] !== 1'bz && !(SCOPE && (j == SCOPE_A_NC || j == SCOPE_B_NC))) n_driven = n_driven + 1;
    end
  endfunction
  reg [LABEL_W-1:0] label = "reset";
  reg [3:0] sets [0:MAX_SETS*RF_WORDS-1];
  reg [8*256-1:0] fname, sname;
  reg [7:0] b;

  task automatic send(input [7:0] v);
    integer j;
    begin
      rx = 0;
      repeat (BAUD_DIV) @(posedge clk);
      for (j = 0; j < 8; j = j + 1) begin
        rx = v[j];
        repeat (BAUD_DIV) @(posedge clk);
      end
      rx = 1;
      repeat (BAUD_DIV) @(posedge clk);
    end
  endtask

  task automatic frames(input integer n);
    integer t;
    begin
      t = nfr + n;
      wait (nfr >= t);
    end
  endtask

  task automatic count;
    begin
      na = 0; nb = 0; ninj = 0; na2 = 0; nb2 = 0; nz = n_driven();
      fork
        begin : cnt_a forever begin @(posedge pa); na = na + 1; end end
        begin : cnt_b forever begin @(posedge pb); nb = nb + 1; end end
        begin : cnt_a2 forever begin @(posedge pa2); na2 = na2 + 1; end end
        begin : cnt_b2 forever begin @(posedge pb2); nb2 = nb2 + 1; end end
        begin : cnt_i forever begin @(posedge inject); ninj = ninj + 1; end end
        begin
          repeat (N_CNT) @(posedge clk);
          disable cnt_a; disable cnt_b; disable cnt_a2; disable cnt_b2; disable cnt_i;
        end
      join
      if (!SCOPE) begin na2 = NO_COPY; nb2 = NO_COPY; end
      nz = nz + n_driven();
    end
  endtask

  task automatic cfg(input pen, input psel);
    begin
      send(CMD_CFG | (pen ? CFG_PEN : 8'h00) | (psel ? CFG_PSEL : 8'h00));
      frames(2);                         // the first frame may carry the status from before the command
    end
  endtask

  initial begin
    repeat (TIMEOUT_CLK) @(posedge clk);
    $display("TB FAIL: timeout after %0d frames", nfr);
    $finish;
  end

  integer s;
  initial begin
    if (!$value$plusargs("OUT=%s", fname)) fname = "tb.txt";
    if (!$value$plusargs("SETS=%s", sname)) sname = "sets.hex";
    if (!$value$plusargs("NSETS=%d", n_sets)) n_sets = 0;
    $readmemh(sname, sets);
    fd = $fopen(fname, "w");
    $fwrite(fd, "S %0d %0d\n", SCOPE, BD_REG);
    repeat (RST_CLK) @(posedge clk);
    $fwrite(fd, "Z reset %0d %0d %0d %0d\n", pa === 1'bz, pb === 1'bz, pa2 === 1'bz, pb2 === 1'bz);
    rst_n = 1;
    label = "powerup";
    frames(1);
    $fwrite(fd, "M ");
    for (i = 0; i < RF_WORDS; i = i + 1) $fwrite(fd, "%x", dut.rf.mem[i]);
    $fwrite(fd, "\n");
    frames(1);
    for (s = 0; s < n_sets; s = s + 1) begin
      $sformat(label, "set%0d", s);
      send(CMD_WRITE);
      for (k = 0; k < RF_WORDS; k = k + 1) send({4'h0, sets[s * RF_WORDS + k]});
      frames(2);
      for (k = 0; k < 2; k = k + 1) begin
        cfg(1, k);
        count;
        $fwrite(fd, "P %0d %0d %0d %0d %0d %0d %0d\n", s, k, na, nb, na2, nb2, nz);
      end
      cfg(1, 0);
      inj_on = 1;
      count;
      inj_on = 0;
      $fwrite(fd, "I %0d %0d %0d %0d\n", s, na, nb, ninj);
      cfg(0, 0);
      $fwrite(fd, "Z %0d %0d %0d %0d %0d\n", s, pa === 1'bz, pb === 1'bz, pa2 === 1'bz, pb2 === 1'bz);
    end
    label = "fault";
    frames(1);
    @(posedge dut.clr);
    force dut.ruler.near_n5_l.O = late;
    repeat (PULSE_AT) @(posedge clk);
    force dut.ruler.far_s3_d = 1'b1;
    repeat (PULSE_CLK) @(posedge clk);
    release dut.ruler.far_s3_d;
    @(posedge dut.clr);
    release dut.ruler.near_n5_l.O;
    label = "clean";
    frames(2);
    rst_n = 0;
    label = "reset";
    repeat (RST_CLK) @(posedge clk);
    rst_n = 1;
    label = "after_reset";
    frames(2);
    $fclose(fd);
    $display("TB PASS: %0d frames, %0d sets", nfr, n_sets);
    $finish;
  end

  // UART receiver: 8N1, LSB first; one line per N_BYTES (count restarts at reset)
  reg [8*N_BYTES-1:0] fr;
  integer nbyte = 0;
  always @(negedge rst_n) nbyte = 0;
  initial forever begin
    @(negedge tx);
    if (rst_n) begin
      repeat (HALF_BIT) @(posedge clk);
      if (tx !== 1'b0) begin
        $display("TB FAIL: start bit");
        $finish;
      end
      b = 8'h00;
      repeat (8) begin
        repeat (BAUD_DIV) @(posedge clk);
        b = {tx, b[7:1]};
      end
      repeat (BAUD_DIV) @(posedge clk);
      if (tx !== 1'b1) begin
        $display("TB FAIL: stop bit");
        $finish;
      end
      fr = {fr[8*(N_BYTES-1)-1:0], b};
      nbyte = nbyte + 1;
      if (nbyte == N_BYTES) begin
        $fwrite(fd, "F %0s %x\n", label, fr);
        nbyte = 0;
        nfr = nfr + 1;
      end
    end
  end
endmodule
