// main.cpp — Verilator harness for the FazyRV ExoTiny RTL (exo_vtop.sv) running Doom.
// Pin-level C++ models: QSPI flash (EBh, continuous read after the first access), QSPI PSRAM (QPI 0Bh read /
// 38h write, 4 wait cycles), ILI9341 on the SPI master (D/C = GPO pad), char-out snoop.
// Output (-H): "key hash cycle" per I_FinishUpdate fetch, same columns as rvsim -xm -H, cycle = clocks since
// the first fetch strobe. Usage: Vexo_vtop image.bin -m <marker pc> -K <key addr> -H out.txt [-c max_cycles]
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>
#include "Vexo_vtop.h"
#include "verilated.h"

static const uint32_t FLASH_BYTES = 16u << 20, RAM_BYTES = 8u << 20;
static const uint32_t RAM_SEL = 0x10000000u, MEM_MASK = 0x00FFFFFFu;
static const unsigned NIB_BITS = 4, BYTE_BITS = 8, ADDR_NIBS = 6, MODE_NIBS = 2, CMD_BITS = 8, DUMMY = 4;
static const unsigned RAM_CMD_NIBS = 2;
static const uint8_t RAM_READ = 0x0B, RAM_WRITE = 0x38;
static const unsigned OEN_SPI_ONLY = 0x1;          // INIT: 35h on io0 (enter QPI) — ignored, the model is QPI
static const unsigned LCD_W = 320, LCD_H = 240;
static const uint8_t LCD_CASET = 0x2A, LCD_PASET = 0x2B, LCD_RAMWR = 0x2C;
static const uint32_t FNV_OFFSET = 2166136261u, FNV_PRIME = 16777619u;
static const unsigned RESET_CYCLES = 16;

static std::vector<uint8_t> flash(FLASH_BYTES, 0xFF), ram(RAM_BYTES, 0);

// ── QSPI devices: one negedge-clk (= SCK rising) step per call while CS is low ──
struct Flash {
    bool crm = false;   // continuous read mode (mode byte A5)
    unsigned n = 0;
    uint32_t cmd = 0, addr = 0;
    void start() { n = 0; cmd = 0; addr = 0; }
    unsigned edge(unsigned sd_o) {   // returns the nibble to drive for the next sample
        unsigned i = n++;
        unsigned a0 = crm ? 0 : CMD_BITS;
        if (!crm && i < CMD_BITS) { cmd = cmd << 1 | (sd_o & 1u); return 0; }
        if (i < a0 + ADDR_NIBS) { addr = addr << NIB_BITS | sd_o; return 0; }
        if (i < a0 + ADDR_NIBS + MODE_NIBS) { crm = true; return 0; }
        unsigned d0 = a0 + ADDR_NIBS + MODE_NIBS + DUMMY;
        if (i < d0) return 0;
        unsigned j = i - d0;                           // set at negedge i, sampled at the end of cycle i
        uint8_t b = flash[(addr + j / 2) & (FLASH_BYTES - 1)];
        return (j & 1) ? (b & 0xF) : (b >> NIB_BITS);
    }
};

struct Psram {
    unsigned n = 0;
    uint32_t cmd = 0, addr = 0;
    bool spi = false;
    uint8_t wbyte = 0;
    void start() { n = 0; cmd = 0; addr = 0; spi = false; }
    unsigned edge(unsigned sd_o, unsigned oen) {
        unsigned i = n++;
        if (i == 0 && oen == OEN_SPI_ONLY) spi = true;
        if (spi) return 0;
        if (i < RAM_CMD_NIBS) { cmd = cmd << NIB_BITS | sd_o; return 0; }
        if (i < RAM_CMD_NIBS + ADDR_NIBS) { addr = addr << NIB_BITS | sd_o; return 0; }
        unsigned d0 = RAM_CMD_NIBS + ADDR_NIBS;
        if (cmd == RAM_WRITE) {
            unsigned j = i - d0;
            if (!(j & 1)) wbyte = (uint8_t)(sd_o << NIB_BITS);
            else ram[(addr + j / 2) & (RAM_BYTES - 1)] = wbyte | (uint8_t)sd_o;
            return 0;
        }
        if (cmd != RAM_READ || i < d0 + DUMMY) return 0;
        unsigned j = i - d0 - DUMMY;
        uint8_t b = ram[(addr + j / 2) & (RAM_BYTES - 1)];
        return (j & 1) ? (b & 0xF) : (b >> NIB_BITS);
    }
};

// ── ILI9341 subset (as rvsim -xm) ──
struct Lcd {
    uint16_t img[LCD_H][LCD_W] = {};
    unsigned cmd = 0, nargs = 0, pxb = 0, bits = 0;
    uint8_t args[4] = {}, sh = 0;
    uint16_t xs = 0, xe = 0, ys = 0, ye = 0, x = 0, y = 0, px = 0;
    void byte(uint8_t b, bool data) {
        if (!data) {
            cmd = b; nargs = 0; pxb = 0;
            if (b == LCD_RAMWR) { x = xs; y = ys; }
            return;
        }
        if (cmd == LCD_CASET || cmd == LCD_PASET) {
            if (nargs < 4) args[nargs++] = b;
            if (nargs == 4) {
                uint16_t s = (uint16_t)(args[0] << 8 | args[1]), e = (uint16_t)(args[2] << 8 | args[3]);
                if (cmd == LCD_CASET) { xs = s; xe = e; } else { ys = s; ye = e; }
            }
            return;
        }
        if (cmd != LCD_RAMWR) return;
        px = (uint16_t)(px << BYTE_BITS | b);
        if (++pxb < 2) return;
        pxb = 0;
        if (x < LCD_W && y < LCD_H) img[y][x] = px;
        if (++x > xe) { x = xs; if (++y > ye) y = ys; }
    }
    void bit(unsigned v, bool dc) {
        sh = (uint8_t)(sh << 1 | v);
        if (++bits == BYTE_BITS) { bits = 0; byte(sh, dc); }
    }
    uint32_t hash() const {
        uint32_t h = FNV_OFFSET;
        for (unsigned yy = 0; yy < LCD_H; yy++)
            for (unsigned xx = 0; xx < LCD_W; xx++) h = (h ^ img[yy][xx]) * FNV_PRIME;
        return h;
    }
};

int main(int argc, char **argv)
{
    const char *image = nullptr, *hash_path = nullptr, *ppm_path = nullptr;
    uint32_t mark = 0xFFFFFFFFu, key = 0;
    uint64_t max_cycles = UINT64_MAX;
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "-m") && i + 1 < argc) mark = (uint32_t)strtoul(argv[++i], nullptr, 0);
        else if (!strcmp(argv[i], "-K") && i + 1 < argc) key = (uint32_t)strtoul(argv[++i], nullptr, 0);
        else if (!strcmp(argv[i], "-H") && i + 1 < argc) hash_path = argv[++i];
        else if (!strcmp(argv[i], "-c") && i + 1 < argc) max_cycles = strtoull(argv[++i], nullptr, 0);
        else if (!strcmp(argv[i], "-F") && i + 1 < argc) ppm_path = argv[++i];
        else image = argv[i];
    }
    if (!image) { fprintf(stderr, "usage: %s image.bin [-m pc -K key -H out] [-c cycles] [-F final.ppm]\n", argv[0]); return 2; }
    FILE *f = fopen(image, "rb");
    if (!f) { perror(image); return 2; }
    size_t n = fread(flash.data(), 1, FLASH_BYTES, f);
    fclose(f);
    fprintf(stderr, "vsim: %zu B image\n", n);
    FILE *hf = hash_path ? fopen(hash_path, "w") : nullptr;

    Verilated::commandArgs(argc, argv);
    auto *top = new Vexo_vtop;
    Flash fl;
    Psram ps;
    static Lcd lcd;
    bool rom_cs = false, ram_cs = false, fetch_q = false, sck_q = false, key_valid = false;
    unsigned sd_next = 0;
    uint32_t prev_key = 0;
    uint64_t cyc = 0, first_fetch = UINT64_MAX, marks = 0;

    top->rst_in = 0;
    for (uint64_t c = 0; c < max_cycles && !Verilated::gotFinish(); c++) {
        top->rst_in = c >= RESET_CYCLES;
        top->mem_sd_i = sd_next;
        top->clk_i = 1;
        top->eval();
        if (top->rst_in) cyc++;
        // probes after the posedge
        if (top->char_valid) { putchar(top->char_data); fflush(stdout); }
        bool sck = top->spi_sck_o;
        if (sck && !sck_q) lcd.bit(top->spi_sdo_o, top->gpo_o);
        sck_q = sck;
        bool fs = top->fetch_stb;
        if (fs && !fetch_q) {
            if (first_fetch == UINT64_MAX) first_fetch = cyc;
            if (top->fetch_adr == mark) {
                uint64_t t = cyc - first_fetch;
                if (key_valid && hf) fprintf(hf, "%u %08X %llu\n", prev_key, lcd.hash(), (unsigned long long)t);
                const uint8_t *k = &ram[key & (RAM_BYTES - 1)];
                prev_key = (uint32_t)k[0] | k[1] << 8 | k[2] << 16 | (uint32_t)k[3] << 24;
                key_valid = (key & ~MEM_MASK) == RAM_SEL;
                if (!(++marks % 10)) fprintf(stderr, "vsim: frame %llu at cycle %llu\n",
                                             (unsigned long long)marks, (unsigned long long)t);
            }
        }
        fetch_q = fs;
        // negedge clk = SCK rising: memories sample sd_o and set the nibble for the next posedge
        top->clk_i = 0;
        top->eval();
        bool rc = !top->mem_cs_rom_on, ac = !top->mem_cs_ram_on;
        if (rc && !rom_cs) fl.start();
        if (ac && !ram_cs) ps.start();
        rom_cs = rc;
        ram_cs = ac;
        unsigned so = top->mem_sd_o;
        sd_next = rc ? fl.edge(so) : ac ? ps.edge(so, top->mem_sd_oen_o) : 0;
    }
    if (hf) fclose(hf);
    if (ppm_path && (f = fopen(ppm_path, "wb"))) {
        fprintf(f, "P6\n%u %u\n255\n", LCD_W, LCD_H);
        for (unsigned y = 0; y < LCD_H; y++)
            for (unsigned x = 0; x < LCD_W; x++) {
                uint16_t c = lcd.img[y][x];
                uint8_t rgb[3] = {(uint8_t)((c >> 11) * 255 / 31), (uint8_t)(((c >> 5) & 63) * 255 / 63),
                                  (uint8_t)((c & 31) * 255 / 31)};
                fwrite(rgb, 3, 1, f);
            }
        fclose(f);
    }
    fprintf(stderr, "vsim: %llu cycles, %llu marker hits\n", (unsigned long long)cyc, (unsigned long long)marks);
    delete top;
    return 0;
}
