// Seed sweep wrappers (not in git): pin plan v3 (FRAME_MARK J13.1, buttons J13.2/3, I2S2 in J3).
`default_nettype none
`define XN(name) \
module name (output wire [1:0] tinyvga_r, tinyvga_g, tinyvga_b, output wire tinyvga_hs, tinyvga_vs, \
             output wire pmod_clk, output wire [2:0] pmod_a, inout wire [3:0] pmod_d, \
             output wire frame_mark, (* keep *) input wire [1:0] btn); \
    wire [7:0] p; \
    icache_fb #(.CACHE_KB(8), .CODE_STORE(1), .FB_SRAMS(5), .TAG_IN_FB(1), .CS_DIRECT(1)) top ( \
        .disp_o(p), .pmod_clk, .pmod_a, .pmod_d, .frame_o(frame_mark)); \
    assign {tinyvga_vs, tinyvga_hs, tinyvga_b, tinyvga_g, tinyvga_r} = p; \
endmodule
`define XJ(name) \
module name (output wire [1:0] tinyvga_r, tinyvga_g, tinyvga_b, output wire tinyvga_hs, tinyvga_vs, \
             output wire pmod_clk, output wire [2:0] pmod_a, inout wire [3:0] pmod_d, \
             output wire frame_mark, (* keep *) input wire [1:0] btn, \
             output wire dac_mclk, dac_sclk, dac_lrck, dac_sdin, adc_mclk, \
             (* keep *) input wire adc_lrck, (* keep *) input wire adc_sclk, (* keep *) input wire adc_sdout); \
    wire [7:0] p; \
    icache_fb #(.CACHE_KB(8), .CODE_STORE(1), .FB_SRAMS(5), .TAG_IN_FB(1), .CS_DIRECT(1), .AUDIO(1), \
                .AUDIO_OUT(1)) top ( \
        .disp_o(p), .pmod_clk, .pmod_a, .pmod_d, .frame_o(frame_mark), \
        .aud_o({adc_mclk, dac_sdin, dac_lrck, dac_sclk, dac_mclk})); \
    assign {tinyvga_vs, tinyvga_hs, tinyvga_b, tinyvga_g, tinyvga_r} = p; \
endmodule
`XJ(x_p8di3_s72)
