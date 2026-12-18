// Seed sweep wrappers (not in git): RGB444 design 1 = fb444_d1 (pcf fb444_d1.pcf via TOP name "fb444").
`default_nettype none
`define XD(name) \
module name (output wire [7:0] j3, j5, output wire frame_mark, (* keep *) input wire [6:0] j6_in, \
             output wire dac_mclk, dac_sclk, dac_lrck, dac_sdin, adc_mclk, \
             (* keep *) input wire adc_lrck, (* keep *) input wire adc_sclk, \
             (* keep *) input wire adc_sdout); \
    fb444 top (.pmod_o({j5, j3}), .frame_o(frame_mark), .aud_o({adc_mclk, dac_sdin, dac_lrck, dac_sclk, dac_mclk})); \
endmodule
`XD(x_fb444_s1)
